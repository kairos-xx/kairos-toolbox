import Foundation
import CryptoKit
import Darwin
import LorybirdProtocol

/// Offline disk snapshots only. No claims of coherent live macOS guest state.
struct SnapshotStore: Sendable {
    private let names = ["Disk.img", "AuxiliaryStorage", "installed.json"]
    let root: URL
    struct Member: Codable, Sendable { let name: String; let bytes: UInt64; let sha256: String; let method: String }
    struct Manifest: Codable, Sendable { let info: SnapshotInfo; let files: [Member]; let ownerAttestedSanitizedBase: Bool }
    private let reserve: UInt64 = 20 * (1 << 30)
    private func localDirectory(_ url: URL) throws {
        try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        guard url.path == url.resolvingSymlinksInPath().path else { throw WireError.invalid }
    }
    private func digest(_ url: URL) throws -> (UInt64, String) {
        let fd = open(url.path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK)
        guard fd >= 0 else { throw WireError.io }; defer { close(fd) }
        var before = stat(), after = stat()
        guard fstat(fd, &before) == 0, (before.st_mode & S_IFMT) == S_IFREG, before.st_size >= 0, before.st_nlink == 1 else { throw WireError.invalid }
        var hash = SHA256(), count: UInt64 = 0, buffer = [UInt8](repeating: 0, count: 1024 * 1024)
        while true {
            try Task.checkCancellation()
            let length = buffer.withUnsafeMutableBytes { Darwin.read(fd, $0.baseAddress, $0.count) }
            if length < 0 && errno == EINTR { continue }
            guard length >= 0 else { throw WireError.io }
            if length == 0 { break }
            buffer.withUnsafeBytes { hash.update(bufferPointer: UnsafeRawBufferPointer(start: $0.baseAddress, count: length)) }
            count += UInt64(length)
        }
        guard fstat(fd, &after) == 0, after.st_size == before.st_size, count == UInt64(before.st_size), after.st_mtimespec.tv_sec == before.st_mtimespec.tv_sec, after.st_mtimespec.tv_nsec == before.st_mtimespec.tv_nsec else { throw WireError.io }
        return (count, hash.finalize().map { String(format: "%02x", $0) }.joined())
    }
    private func clone(_ source: URL, to destination: URL) throws -> String {
        guard source.path == source.resolvingSymlinksInPath().path, !FileManager.default.fileExists(atPath: destination.path) else { throw WireError.invalid }
        if clonefile(source.path, destination.path, 0) == 0 { return "APFS copy-on-write clone" }
        // Fallback deliberately checks logical bytes + reserve, not APFS guesses.
        guard !FileManager.default.fileExists(atPath: destination.path),
              let logical = try source.resourceValues(forKeys: [.fileSizeKey]).fileSize, logical >= 0,
              let available = try destination.deletingLastPathComponent().resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey]).volumeAvailableCapacityForImportantUsage,
              available >= 0, UInt64(available) >= UInt64(logical) + reserve else { throw WireError.tooLarge }
        try FileManager.default.copyItem(at: source, to: destination)
        return "ordinary copy (logical capacity verified)"
    }
    func create(from vm: URL, kind: String, name: String, sanitized: Bool, sourceInstanceID: UUID, parentSnapshotID: UUID?, report: (String) -> Void) throws -> SnapshotInfo {
        guard ["snapshot", "base", "os-base"].contains(kind), kind != "base" || sanitized else { throw WireError.invalid }
        let info = SnapshotInfo(id: UUID(), kind: kind, name: name, createdAt: Date(), sourceInstanceID: sourceInstanceID, parentSnapshotID: parentSnapshotID)
        try localDirectory(root)
        let stage = root.appendingPathComponent(".partial-\(info.id.uuidString)", isDirectory: true), destination = root.appendingPathComponent(info.id.uuidString, isDirectory: true)
        guard mkdir(stage.path, 0o700) == 0 else { throw WireError.io }
        var sourceStamps = [String: URLResourceValues](), members = [Member]()
        let keys: Set<URLResourceKey> = [.fileSizeKey, .contentModificationDateKey, .fileResourceIdentifierKey]
        for name in names { let path = vm.appendingPathComponent(name); sourceStamps[name] = try path.resourceValues(forKeys: keys) }
        for name in names {
            report("Capture \(name)")
            let original = vm.appendingPathComponent(name), copy = stage.appendingPathComponent(name), method = try clone(original, to: copy)
            report("Hash \(name) — reads complete logical content")
            let (bytes, hash) = try digest(copy); guard chmod(copy.path, 0o400) == 0 else { throw WireError.io }
            members.append(Member(name: name, bytes: bytes, sha256: hash, method: method))
        }
        for name in names {
            let now = try vm.appendingPathComponent(name).resourceValues(forKeys: keys)
            guard let before = sourceStamps[name], before.fileSize == now.fileSize, before.contentModificationDate == now.contentModificationDate,
                  (before.fileResourceIdentifier as? NSObject) == (now.fileResourceIdentifier as? NSObject) else { throw WireError.io }
        }
        try Bridge.write(Manifest(info: info, files: members, ownerAttestedSanitizedBase: sanitized), to: stage.appendingPathComponent("manifest.json"), max: 32_768)
        guard chmod(stage.appendingPathComponent("manifest.json").path, 0o400) == 0,
              renameatx_np(AT_FDCWD, stage.path, AT_FDCWD, destination.path, UInt32(RENAME_EXCL)) == 0,
              chmod(destination.path, 0o500) == 0 else { throw WireError.io }
        return info
    }
    func list() throws -> [SnapshotInfo] {
        guard FileManager.default.fileExists(atPath: root.path) else { return [] }
        guard root.path == root.resolvingSymlinksInPath().path else { throw WireError.invalid }
        return try FileManager.default.contentsOfDirectory(at: root, includingPropertiesForKeys: [.isDirectoryKey]).compactMap { url in
            guard let id = UUID(uuidString: url.lastPathComponent), let manifest = try? manifest(at: root.appendingPathComponent(url.lastPathComponent, isDirectory: true)), manifest.info.id == id else { return nil }
            return manifest.info
        }.sorted { $0.createdAt > $1.createdAt }
    }
    private func manifest(at path: URL) throws -> Manifest {
        guard path.path == path.resolvingSymlinksInPath().path else { throw WireError.invalid }
        var directory = stat()
        guard lstat(path.path, &directory) == 0, (directory.st_mode & S_IFMT) == S_IFDIR, (directory.st_mode & 0o777) == 0o500 else { throw WireError.invalid }
        for name in names + ["manifest.json"] {
            var member = stat()
            guard lstat(path.appendingPathComponent(name).path, &member) == 0, (member.st_mode & S_IFMT) == S_IFREG, (member.st_mode & 0o777) == 0o400 else { throw WireError.invalid }
        }
        let manifest = try Bridge.decode(Manifest.self, at: path.appendingPathComponent("manifest.json"), max: 32_768)
        guard manifest.files.map(\.name).sorted() == names.sorted(), Set(manifest.files.map(\.name)).count == names.count else { throw WireError.invalid }
        return manifest
    }
    func restore(snapshot id: UUID, instances: URL, instanceID: UUID, kind: String, report: (String) -> Void) throws -> (URL, SnapshotInfo) {
        let source = root.appendingPathComponent(id.uuidString, isDirectory: true), manifest = try manifest(at: source)
        guard manifest.info.id == id, manifest.info.kind == kind, kind != "base" || manifest.ownerAttestedSanitizedBase else { throw WireError.invalid }
        try localDirectory(instances)
        let stage = instances.appendingPathComponent(".partial-\(instanceID.uuidString)", isDirectory: true), destination = instances.appendingPathComponent(instanceID.uuidString, isDirectory: true)
        guard mkdir(stage.path, 0o700) == 0 else { throw WireError.io }
        for member in manifest.files {
            report("Verify snapshot \(member.name)")
            let original = source.appendingPathComponent(member.name), (bytes, hash) = try digest(original)
            guard bytes == member.bytes, hash == member.sha256 else { throw WireError.invalid }
            let copy = stage.appendingPathComponent(member.name); _ = try clone(original, to: copy)
            report("Verify new clone \(member.name)")
            let (copiedBytes, copiedHash) = try digest(copy)
            guard copiedBytes == member.bytes, copiedHash == member.sha256, chmod(copy.path, 0o600) == 0 else { throw WireError.invalid }
        }
        guard renameatx_np(AT_FDCWD, stage.path, AT_FDCWD, destination.path, UInt32(RENAME_EXCL)) == 0 else { throw WireError.io }
        return (destination, manifest.info)
    }
}
