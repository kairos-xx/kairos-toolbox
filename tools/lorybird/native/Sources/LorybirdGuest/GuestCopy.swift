import Foundation
import CryptoKit
import Darwin
import LorybirdProtocol

/// Files and directories are addressed relative to the selected exchange and
/// guest workspace. Each parent is pinned; no path traversal or symlink follows.
final class GuestCopy {
    private let maxBytes: UInt64
    private let maxEntries: Int
    private let deadline: Date
    private var entries = [CopyEntry](), count = 0
    private var copied: UInt64 = 0
    private var appBundle = false
    private let current: () -> Bool
    private let progress: (CopyProgress) -> Void
    private var lastProgress = Date.distantPast
    init(policy: GuestExecutionPolicy, request: CopyRequest, current: @escaping () -> Bool, progress: @escaping (CopyProgress) -> Void) { self.current = current; self.progress = progress; maxBytes = policy.maxCopyBytes; maxEntries = policy.maxCopyEntries; deadline = Date().addingTimeInterval(Double(min(policy.maxCopySeconds, request.timeoutSeconds ?? 120))) }
    func copy(_ request: CopyRequest, policy: GuestExecutionPolicy) -> CopyResult {
        var stagingDescription: String?
        do {
            try request.validate(); notify("Validating transfer", force: true)
            guard let exchange = policy.exchange else { throw WireError.invalid }
            let pulling = request.direction == "pull"
            guard !pulling || policy.allowPull else { throw WireError.invalid }
            let sourceRoot = pulling ? policy.directory : exchange, destinationRoot = pulling ? exchange : policy.directory
            let src = open(sourceRoot.path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW)
            guard src >= 0 else { throw WireError.io }; defer { close(src) }
            let dst = open(destinationRoot.path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW)
            guard dst >= 0 else { throw WireError.io }; defer { close(dst) }
            let source = try CopyRequest.components(request.source), destination = try CopyRequest.components(request.destination)
            let parentA = try parent(from: src, components: source); defer { close(parentA) }
            let parentB = try parent(from: dst, components: destination); defer { close(parentB) }
            guard let a = source.last, let b = destination.last else { throw WireError.invalid }
            appBundle = a.lowercased().hasSuffix(".app") && b.lowercased().hasSuffix(".app")
            var info = stat()
            guard fstatat(parentA, a, &info, AT_SYMLINK_NOFOLLOW) == 0 else { throw WireError.io }
            guard !appBundle || (info.st_mode & S_IFMT) == S_IFDIR else { throw WireError.invalid }
            var existing = stat()
            guard fstatat(parentB, b, &existing, AT_SYMLINK_NOFOLLOW) != 0, errno == ENOENT else { throw WireError.invalid }
            let temporary = ".lorybird-partial-\(UUID().uuidString)" + (appBundle ? ".app" : "")
            let stagedRelative = (Array(destination.dropLast()) + [temporary]).joined(separator: "/")
            stagingDescription = stagedRelative
            try item(sourceParent: parentA, sourceName: a, destParent: parentB, destName: temporary, sourcePath: request.source, destPath: request.destination, depth: 0, relative: [])
            var signatureVerified: Bool?
            if appBundle {
                notify("Verifying app signature", force: true)
                // Verify actual signature before giving the bundle its final name.
                let verifier = try GuestExecutionPolicy(directory: policy.directory, executables: ["/usr/bin/codesign"], exchange: nil)
                let stagedBundle = destinationRoot.appendingPathComponent(stagedRelative).path
                let remaining = max(1, min(30, Int(deadline.timeIntervalSinceNow)))
                let proof = try GuestProcess.run(RunRequest(argv: ["/usr/bin/codesign", "--verify", "--deep", "--strict", stagedBundle], timeoutSeconds: remaining), policy: verifier, current: current)
                let valid = proof.exitCode == 0 && !proof.cancelled && !proof.timedOut && !proof.truncated
                guard valid else { return CopyResult(complete: false, entries: entries, message: "Staged bundle signature verification failed: \(proof.output.prefix(4096)); retained only at \(stagedRelative); no re-signing performed", signatureVerified: false) }
                signatureVerified = true
            }
            guard current(), Date() < deadline else { throw WireError.revoked }
            // Atomic final-name publication, refusing a racing pre-existing destination.
            guard renameatx_np(parentB, temporary, parentB, b, UInt32(RENAME_EXCL)) == 0 else { throw WireError.io }
            stagingDescription = nil; notify("Published verified transfer", force: true)
            return CopyResult(complete: true, entries: entries, message: "Verified \(pulling ? "guest-to-host" : "host-to-guest") transfer; final destination atomically published without overwrite", signatureVerified: signatureVerified)
        } catch { return CopyResult(complete: false, entries: entries, message: "Copy stopped: \(error.localizedDescription). Final destination was not published. Staging retained if created: \(stagingDescription ?? "none").") }
    }
    private func notify(_ stage: String, force: Bool = false) {
        let now = Date(); if force || now.timeIntervalSince(lastProgress) >= 0.5 { lastProgress = now; progress(CopyProgress(bytesCopied: copied, filesVerified: entries.count, stage: stage)) }
    }
    private func check() throws {
        guard current() else { throw WireError.revoked }
        guard Date() < deadline else { throw WireError.timeout }
        guard count < maxEntries else { throw WireError.tooLarge }
    }
    private func parent(from root: Int32, components: [String]) throws -> Int32 {
        var fd = dup(root); guard fd >= 0 else { throw WireError.io }
        for name in components.dropLast() {
            let next = openat(fd, name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW)
            close(fd); guard next >= 0 else { throw WireError.io }; fd = next
        }
        return fd
    }
    private func item(sourceParent: Int32, sourceName: String, destParent: Int32, destName: String, sourcePath: String, destPath: String, depth: Int, relative: [String]) throws {
        try check(); count += 1
        guard depth <= 16 else { throw WireError.tooLarge }
        var info = stat()
        guard fstatat(sourceParent, sourceName, &info, AT_SYMLINK_NOFOLLOW) == 0 else { throw WireError.io }
        switch info.st_mode & S_IFMT {
        case S_IFREG:
            try file(sourceParent: sourceParent, sourceName: sourceName, destParent: destParent, destName: destName, sourcePath: sourcePath, destPath: destPath)
        case S_IFDIR:
            let source = openat(sourceParent, sourceName, O_RDONLY | O_DIRECTORY | O_NOFOLLOW)
            guard source >= 0 else { throw WireError.io }; defer { close(source) }
            guard mkdirat(destParent, destName, 0o700) == 0 else { throw WireError.io }
            let destination = openat(destParent, destName, O_RDONLY | O_DIRECTORY | O_NOFOLLOW)
            guard destination >= 0 else { throw WireError.io }; defer { close(destination) }
            let duplicate = dup(source)
            guard duplicate >= 0 else { throw WireError.io }
            guard let directory = fdopendir(duplicate) else { close(duplicate); throw WireError.io }
            defer { closedir(directory) }
            var names = [String]()
            while let record = readdir(directory) {
                try check()
                let capacity = MemoryLayout.size(ofValue: record.pointee.d_name)
                let name = withUnsafePointer(to: &record.pointee.d_name) { pointer in pointer.withMemoryRebound(to: CChar.self, capacity: capacity) { String(validatingUTF8: $0) } }
                guard let name else { throw WireError.invalid }
                if name == "." || name == ".." { continue }
                guard try CopyRequest.components(name).count == 1 else { throw WireError.invalid }
                guard names.count < maxEntries else { throw WireError.tooLarge }; names.append(name)
            }
            for name in names.sorted() {
                try item(sourceParent: source, sourceName: name, destParent: destination, destName: name, sourcePath: sourcePath + "/" + name, destPath: destPath + "/" + name, depth: depth + 1, relative: relative + [name])
            }
            if appBundle { try preserveMetadata(source: source, destination: destination, mode: info.st_mode) }
        case S_IFLNK:
            guard appBundle, !relative.isEmpty else { throw WireError.invalid }
            try bundleLink(sourceParent: sourceParent, sourceName: sourceName, destParent: destParent, destName: destName, sourcePath: sourcePath, destPath: destPath, relative: relative)
        default: throw WireError.invalid // Sockets, devices and FIFOs are refused.
        }
    }
    private func file(sourceParent: Int32, sourceName: String, destParent: Int32, destName: String, sourcePath: String, destPath: String) throws {
        let source = openat(sourceParent, sourceName, O_RDONLY | O_NOFOLLOW | O_NONBLOCK)
        guard source >= 0 else { throw WireError.io }; defer { close(source) }
        var st = stat()
        guard fstat(source, &st) == 0, (st.st_mode & S_IFMT) == S_IFREG, st.st_nlink == 1, st.st_size >= 0, UInt64(st.st_size) <= maxBytes - copied else { throw WireError.tooLarge }
        let destination = openat(destParent, destName, O_CREAT | O_EXCL | O_RDWR | O_NOFOLLOW, 0o600)
        guard destination >= 0 else { throw WireError.io }; defer { close(destination) }
        var digest = SHA256(), size: UInt64 = 0, buffer = [UInt8](repeating: 0, count: 65536)
        while true {
            guard current(), Date() < deadline else { throw WireError.revoked }
            let n = buffer.withUnsafeMutableBytes { read(source, $0.baseAddress, $0.count) }
            guard n >= 0 else { if errno == EINTR { continue }; throw WireError.io }
            if n == 0 { break }
            guard UInt64(n) <= maxBytes - copied else { throw WireError.tooLarge }
            let data = Data(buffer.prefix(n)); digest.update(data: data)
            try data.withUnsafeBytes { bytes in
                guard let start = bytes.baseAddress else { throw WireError.io }
                var sent = 0
                while sent < n {
                    let written = write(destination, start.advanced(by: sent), n - sent)
                    guard written > 0 else { if errno == EINTR { continue }; throw WireError.io }; sent += written
                }
            }
            size += UInt64(n); copied += UInt64(n); notify("Copying bytes")
        }
        if appBundle { try preserveMetadata(source: source, destination: destination, mode: st.st_mode) }
        var after = stat(); guard fstat(source, &after) == 0, after.st_size >= 0, UInt64(after.st_size) == size, st.st_size == after.st_size, st.st_mtimespec.tv_sec == after.st_mtimespec.tv_sec, st.st_mtimespec.tv_nsec == after.st_mtimespec.tv_nsec, fsync(destination) == 0, lseek(destination, 0, SEEK_SET) == 0 else { throw WireError.io }
        let original = digest.finalize(); var verified = SHA256(), checked: UInt64 = 0
        while true {
            guard current(), Date() < deadline else { throw WireError.revoked }
            let n = buffer.withUnsafeMutableBytes { read(destination, $0.baseAddress, $0.count) }
            guard n >= 0 else { if errno == EINTR { continue }; throw WireError.io }
            if n == 0 { break }; checked += UInt64(n); guard checked <= size else { throw WireError.io }; verified.update(data: Data(buffer.prefix(n)))
        }
        guard checked == size, original == verified.finalize() else { throw WireError.io }
        entries.append(CopyEntry(source: sourcePath, destination: destPath, bytes: size, sha256: original.map { String(format: "%02x", $0) }.joined(), mode: appBundle ? UInt16(st.st_mode & 0o777) : nil)); notify("Verified file")
    }
    private func preserveMetadata(source: Int32, destination: Int32, mode: mode_t) throws {
        guard mode & (S_ISUID | S_ISGID) == 0 else { throw WireError.invalid }
        // Copy metadata, including extended attributes/resource forks if exposed
        // by the guest mount. A VZ transfer must still pass codesign verification.
        guard fcopyfile(source, destination, nil, copyfile_flags_t(COPYFILE_METADATA)) == 0,
              fchmod(destination, mode & 0o777) == 0 else { throw WireError.io }
    }
    private func bundleLink(sourceParent: Int32, sourceName: String, destParent: Int32, destName: String, sourcePath: String, destPath: String, relative: [String]) throws {
        var buffer = [UInt8](repeating: 0, count: 4096)
        let count = buffer.withUnsafeMutableBytes { raw in readlinkat(sourceParent, sourceName, raw.baseAddress?.assumingMemoryBound(to: CChar.self), raw.count) }
        guard count > 0, count < buffer.count, let target = String(bytes: buffer.prefix(count), encoding: .utf8), !target.hasPrefix("/") else { throw WireError.invalid }
        // Resolve lexically from the link's bundle-relative parent. Every link
        // is independently checked; even chains cannot introduce an escape.
        var stack = Array(relative.dropLast())
        for component in target.split(separator: "/", omittingEmptySubsequences: false) {
            if component == "." || component.isEmpty { continue }
            if component == ".." { guard !stack.isEmpty else { throw WireError.invalid }; stack.removeLast() }
            else { stack.append(String(component)) }
        }
        guard symlinkat(target, destParent, destName) == 0 else { throw WireError.io }
        let payload = Data(target.utf8), digest = SHA256.hash(data: payload).map { String(format: "%02x", $0) }.joined()
        entries.append(CopyEntry(source: sourcePath, destination: destPath, bytes: UInt64(payload.count), sha256: digest, kind: "symlink"))
    }
}
