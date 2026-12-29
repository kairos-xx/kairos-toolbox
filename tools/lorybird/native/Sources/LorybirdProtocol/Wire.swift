import Foundation
import Darwin

public struct Command: Codable, Sendable {
    public let session: UUID
    public let id: UUID
    public let operation: Operation
    public let x: Double?
    public let y: Double?
    public let key: UInt16?
    public let text: String?
    public let modifiers: [Modifier]?
    public let configuration: Configuration?
    public let run: RunRequest?
    public let copy: CopyRequest?
    public let shareUpdate: ShareUpdate?
    public let snapshot: SnapshotRequest?
    public let target: String?
    public let logRequest: LogRequest?
    public let forward: ForwardRequest?
    public enum Modifier: String, Codable, Sendable { case command, shift, control, option }
    public init(session: UUID, id: UUID = UUID(), operation: Operation,
                x: Double? = nil, y: Double? = nil, key: UInt16? = nil, text: String? = nil, modifiers: [Modifier]? = nil, configuration: Configuration? = nil, run: RunRequest? = nil, copy: CopyRequest? = nil, shareUpdate: ShareUpdate? = nil, snapshot: SnapshotRequest? = nil, target: String? = nil, logRequest: LogRequest? = nil, forward: ForwardRequest? = nil) {
        self.session = session; self.id = id; self.operation = operation
        self.x = x; self.y = y; self.key = key; self.text = text; self.modifiers = modifiers; self.configuration = configuration; self.run = run; self.copy = copy; self.shareUpdate = shareUpdate; self.snapshot = snapshot; self.target = target; self.logRequest = logRequest; self.forward = forward
    }
    public enum Operation: String, Codable, Sendable {
        case status, screenshot, click, rightClick, doubleClick, move, scroll, key, text, clipboardRead, clipboardWrite, configure, create, start, stop, share, authorizeGuest, run, copy, telemetry, snapshot, list, stopAll, forceStopAll, select, restart, pause, resume, logs, sshInfo, expose, verifiedShutdown
    }
    public func validate() throws {
        guard (operation == .configure) == (configuration != nil), (operation == .run) == (run != nil), (operation == .copy) == (copy != nil), operation == .share || shareUpdate == nil, (operation == .snapshot) == (snapshot != nil), (operation == .logs) == (logRequest != nil), (operation == .expose) == (forward != nil) else { throw WireError.invalid }
        if let target { guard target.utf8.count <= 36, target.utf8.allSatisfy({ (48...57).contains($0) || (65...70).contains($0) || (97...102).contains($0) || $0 == 45 }) else { throw WireError.invalid } }
        try configuration?.validate(); try run?.validate(); try copy?.validate(); try shareUpdate?.validate(); try snapshot?.validate(); try logRequest?.validate(); try forward?.validate()
        switch operation {
        case .click, .rightClick, .doubleClick, .move:
            guard let x, let y, x.isFinite, y.isFinite, (0...1).contains(x), (0...1).contains(y), key == nil, text == nil, modifiers?.isEmpty != false else { throw WireError.invalid }
        case .scroll:
            guard let x, let y, x.isFinite, y.isFinite, (-1200...1200).contains(x), (-1200...1200).contains(y), key == nil, text == nil, modifiers?.isEmpty != false else { throw WireError.invalid }
        case .key:
            guard let key, key <= 127, x == nil, y == nil, text == nil, (modifiers?.count ?? 0) <= 4 else { throw WireError.invalid }
        case .text, .clipboardWrite:
            guard let text, text.utf8.count <= 4_096, x == nil, y == nil, key == nil, modifiers?.isEmpty != false else { throw WireError.invalid }
        default:
            guard x == nil, y == nil, key == nil, text == nil, modifiers?.isEmpty != false else { throw WireError.invalid }
        }
    }
}

public struct Configuration: Codable, Sendable {
    public let cpu: Int?
    public let memoryGiB: Int?
    public let diskGiB: Int?
    public let width: Int?
    public let height: Int?
    public let network: Bool?
    public func validate() throws {
        guard cpu.map({ (2...32).contains($0) }) ?? true,
              memoryGiB.map({ (4...64).contains($0) }) ?? true,
              diskGiB.map({ (64...512).contains($0) }) ?? true,
              width.map({ (640...3840).contains($0) }) ?? true,
              height.map({ (480...2160).contains($0) }) ?? true else { throw WireError.invalid }
    }
}
public struct RunRequest: Codable, Sendable {
    public let argv: [String]
    public let timeoutSeconds: Int
    public init(argv: [String], timeoutSeconds: Int) { self.argv = argv; self.timeoutSeconds = timeoutSeconds }
    public func validate() throws {
        guard let executable = argv.first, executable.hasPrefix("/"), !executable.contains("\0"),
              (1...64).contains(argv.count), (1...120).contains(timeoutSeconds),
              argv.allSatisfy({ !$0.contains("\0") && $0.utf8.count <= 4096 }),
              argv.reduce(0, { $0 + $1.utf8.count }) <= 16_384 else { throw WireError.invalid }
    }
}
public struct CopyRequest: Codable, Sendable {
    public let source: String
    public let destination: String
    public let timeoutSeconds: Int?
    public let direction: String?
    public init(source: String, destination: String, timeoutSeconds: Int? = nil, direction: String? = nil) { self.source = source; self.destination = destination; self.timeoutSeconds = timeoutSeconds; self.direction = direction }
    public static func components(_ value: String) throws -> [String] {
        let components = value.split(separator: "/", omittingEmptySubsequences: false).map(String.init)
        guard !value.hasPrefix("/"), !value.contains("\0"), (1...16).contains(components.count), components.allSatisfy({ !$0.isEmpty && $0 != "." && $0 != ".." && $0.utf8.count <= 200 }) else { throw WireError.invalid }
        return components
    }
    public func validate() throws { _ = try Self.components(source); _ = try Self.components(destination); guard (1...600).contains(timeoutSeconds ?? 120), ["push", "pull"].contains(direction ?? "push") else { throw WireError.invalid } }
}
public struct CopyProgress: Codable, Sendable {
    public let bytesCopied: UInt64
    public let filesVerified: Int
    public let stage: String
    public init(bytesCopied: UInt64, filesVerified: Int, stage: String) { self.bytesCopied = bytesCopied; self.filesVerified = filesVerified; self.stage = stage }
}
public struct CopyEntry: Codable, Sendable {
    public let source: String
    public let destination: String
    public let bytes: UInt64
    public let sha256: String
    public let kind: String
    public let mode: UInt16?
    public init(source: String, destination: String, bytes: UInt64, sha256: String, kind: String = "file", mode: UInt16? = nil) { self.source = source; self.destination = destination; self.bytes = bytes; self.sha256 = sha256; self.kind = kind; self.mode = mode }
}
public struct CopyResult: Codable, Sendable {
    public let complete: Bool
    public let entries: [CopyEntry]
    public let message: String
    public let signatureVerified: Bool?
    public init(complete: Bool, entries: [CopyEntry], message: String, signatureVerified: Bool? = nil) { self.complete = complete; self.entries = entries; self.message = message; self.signatureVerified = signatureVerified }
}
public struct SharedFolder: Codable, Sendable {
    public let name: String
    public let path: String
    public let writable: Bool
    public init(name: String, path: String, writable: Bool) { self.name = name; self.path = path; self.writable = writable }
}
public struct ShareUpdate: Codable, Sendable {
    public let action: String
    public let name: String?
    public let path: String?
    public let writable: Bool?
    public func validate() throws {
        switch action {
        case "list": guard name == nil, path == nil, writable == nil else { throw WireError.invalid }
        case "add", "remove":
            guard let name, (1...40).contains(name.utf8.count), name.utf8.allSatisfy({ (65...90).contains($0) || (97...122).contains($0) || (48...57).contains($0) || $0 == 45 }), name != "Exchange", !name.hasPrefix("AgentBridge-") else { throw WireError.invalid }
            if action == "add" { guard let path, path.hasPrefix("/"), !path.contains("\0"), writable != nil else { throw WireError.invalid } }
            else { guard path == nil, writable == nil else { throw WireError.invalid } }
        default: throw WireError.invalid
        }
    }
}
public struct SnapshotRequest: Codable, Sendable {
    public let action: String
    public let id: UUID?
    public let name: String?
    public init(action: String, id: UUID? = nil, name: String? = nil) { self.action = action; self.id = id; self.name = name }
    public func validate() throws {
        switch action {
        case "list": guard id == nil, name == nil else { throw WireError.invalid }
        case "create", "prepareBase", "captureOSSeed": guard id == nil, (name?.utf8.count ?? 0) <= 80 else { throw WireError.invalid }
        case "restore", "cloneBase", "launchBase", "cloneOSSeed": guard id != nil, name == nil else { throw WireError.invalid }
        default: throw WireError.invalid
        }
    }
}
public struct SnapshotInfo: Codable, Sendable {
    public let id: UUID
    public let kind: String
    public let name: String
    public let createdAt: Date
    public let sourceInstanceID: UUID?
    public let parentSnapshotID: UUID?
    public init(id: UUID, kind: String, name: String, createdAt: Date, sourceInstanceID: UUID? = nil, parentSnapshotID: UUID? = nil) { self.id = id; self.kind = kind; self.name = name; self.createdAt = createdAt; self.sourceInstanceID = sourceInstanceID; self.parentSnapshotID = parentSnapshotID }
}
public struct LogRequest: Codable, Sendable {
    public let minutes: Int
    public let limit: Int
    public let includeMessage: Bool
    public init(minutes: Int, limit: Int, includeMessage: Bool) { self.minutes = minutes; self.limit = limit; self.includeMessage = includeMessage }
    public func validate() throws { guard (1...60).contains(minutes), (1...500).contains(limit) else { throw WireError.invalid } }
}
public struct LogRow: Codable, Sendable {
    public let timestamp: String
    public let process: String?
    public let subsystem: String?
    public let category: String?
    public let level: String?
    public let message: String?
    public init(timestamp: String, process: String? = nil, subsystem: String? = nil, category: String? = nil, level: String? = nil, message: String? = nil) { self.timestamp = timestamp; self.process = process; self.subsystem = subsystem; self.category = category; self.level = level; self.message = message }
}
public struct LogResult: Codable, Sendable {
    public let scope: String
    public let complete: Bool
    public let entries: [LogRow]
    public init(scope: String, complete: Bool, entries: [LogRow]) { self.scope = scope; self.complete = complete; self.entries = entries }
}
public struct ForwardRequest: Codable, Sendable {
    public let action: String
    public let port: UInt16?
    public init(action: String, port: UInt16? = nil) { self.action = action; self.port = port }
    public func validate() throws {
        guard action == "list" && port == nil || ["add", "remove"].contains(action) && (port ?? 0) > 0 else { throw WireError.invalid }
    }
}
public struct LocalRoute: Codable, Sendable {
    public let instanceID: UUID
    public let guestPort: UInt16
    public let url: String
    public let mode: String
    public let expiresAt: Date
    public let serviceVerified: Bool
    public init(instanceID: UUID, guestPort: UInt16, url: String, mode: String, expiresAt: Date, serviceVerified: Bool) { self.instanceID = instanceID; self.guestPort = guestPort; self.url = url; self.mode = mode; self.expiresAt = expiresAt; self.serviceVerified = serviceVerified }
}
public struct SSHEndpoint: Codable, Sendable {
    public let address: String
    public let port: Int
    public let username: String
    public let hostPublicKey: String
    public init(address: String, port: Int, username: String, hostPublicKey: String) { self.address = address; self.port = port; self.username = username; self.hostPublicKey = hostPublicKey }
}
public struct HostMetrics: Codable, Sendable {
    public let scope: String
    public let hostAppPID: Int32
    public let appPeakRSSBytes: UInt64?
    public let appUserCPUSeconds: Double?
    public let appSystemCPUSeconds: Double?
    public let configuredVCPU: Int
    public let configuredMemoryBytes: UInt64
    public let diskLogicalBytes: Int64?
    public let diskAllocatedBytes: Int64?
    public init(scope: String, hostAppPID: Int32, appPeakRSSBytes: UInt64?, appUserCPUSeconds: Double?, appSystemCPUSeconds: Double?, configuredVCPU: Int, configuredMemoryBytes: UInt64, diskLogicalBytes: Int64?, diskAllocatedBytes: Int64?) {
        self.scope = scope; self.hostAppPID = hostAppPID; self.appPeakRSSBytes = appPeakRSSBytes; self.appUserCPUSeconds = appUserCPUSeconds; self.appSystemCPUSeconds = appSystemCPUSeconds; self.configuredVCPU = configuredVCPU; self.configuredMemoryBytes = configuredMemoryBytes; self.diskLogicalBytes = diskLogicalBytes; self.diskAllocatedBytes = diskAllocatedBytes
    }
}
public struct GuestProcessMetrics: Codable, Sendable {
    public let pid: Int32
    public let name: String?
    public let residentBytes: UInt64?
    public let userTimeRaw: UInt64?
    public let systemTimeRaw: UInt64?
    public init(pid: Int32, name: String?, residentBytes: UInt64?, userTimeRaw: UInt64?, systemTimeRaw: UInt64?) { self.pid = pid; self.name = name; self.residentBytes = residentBytes; self.userTimeRaw = userTimeRaw; self.systemTimeRaw = systemTimeRaw }
}
public struct GuestMetrics: Codable, Sendable {
    public let scope: String
    public let sampledAt: Date
    public let uptimeSeconds: Double?
    public let logicalCPU: Int
    public let cpuTicks: [UInt32]?
    public let physicalMemoryBytes: UInt64
    public let freeMemoryBytes: UInt64?
    public let activeMemoryBytes: UInt64?
    public let inactiveMemoryBytes: UInt64?
    public let guestRootCapacityBytes: Int64?
    public let guestRootAvailableBytes: Int64?
    public let processes: [GuestProcessMetrics]
    public let processCountTruncated: Bool
    public init(scope: String, sampledAt: Date, logicalCPU: Int, cpuTicks: [UInt32]?, physicalMemoryBytes: UInt64, freeMemoryBytes: UInt64?, activeMemoryBytes: UInt64?, inactiveMemoryBytes: UInt64?, guestRootCapacityBytes: Int64?, guestRootAvailableBytes: Int64?, processes: [GuestProcessMetrics], processCountTruncated: Bool, uptimeSeconds: Double? = nil) {
        self.scope = scope; self.sampledAt = sampledAt; self.uptimeSeconds = uptimeSeconds; self.logicalCPU = logicalCPU; self.cpuTicks = cpuTicks; self.physicalMemoryBytes = physicalMemoryBytes; self.freeMemoryBytes = freeMemoryBytes; self.activeMemoryBytes = activeMemoryBytes; self.inactiveMemoryBytes = inactiveMemoryBytes; self.guestRootCapacityBytes = guestRootCapacityBytes; self.guestRootAvailableBytes = guestRootAvailableBytes; self.processes = processes; self.processCountTruncated = processCountTruncated
    }
}
public struct InstanceSummary: Codable, Sendable {
    public let id: UUID
    public let shortID: String
    public let selected: Bool
    public let state: String
    public let cpu: Int
    public let memoryGiB: Int
    public let diskGiB: Int
    public init(id: UUID, selected: Bool, state: String, cpu: Int, memoryGiB: Int, diskGiB: Int) {
        self.id = id; shortID = String(id.uuidString.replacingOccurrences(of: "-", with: "").prefix(8)).lowercased(); self.selected = selected; self.state = state; self.cpu = cpu; self.memoryGiB = memoryGiB; self.diskGiB = diskGiB
    }
}
public struct VMState: Codable, Sendable {
    public let phase: String
    public let installed: Bool
    public let running: Bool
    public let busy: Bool
    public let progress: Double?
    public let share: String?
    public let writeAllowed: Bool
    public let guestConnectionFile: String?
    public let metrics: HostMetrics?
    public let shares: [SharedFolder]?
    public let instanceID: UUID?
    public init(phase: String, installed: Bool, running: Bool, busy: Bool, progress: Double?, share: String?, writeAllowed: Bool, guestConnectionFile: String? = nil, metrics: HostMetrics? = nil, shares: [SharedFolder]? = nil, instanceID: UUID? = nil) {
        self.phase = phase; self.installed = installed; self.running = running; self.busy = busy; self.progress = progress; self.share = share; self.writeAllowed = writeAllowed; self.guestConnectionFile = guestConnectionFile; self.metrics = metrics; self.shares = shares; self.instanceID = instanceID
    }
}
public struct ProcessResult: Codable, Sendable {
    public let exitCode: Int32?
    public let timedOut: Bool
    public let cancelled: Bool
    public let truncated: Bool
    public let output: String
    public init(exitCode: Int32?, timedOut: Bool, cancelled: Bool, truncated: Bool, output: String) {
        self.exitCode = exitCode; self.timedOut = timedOut; self.cancelled = cancelled; self.truncated = truncated; self.output = output
    }
}
public struct Reply: Codable, Sendable {
    public let id: UUID
    public let ok: Bool
    public let message: String
    public let text: String?
    public let png: Data?
    public let vm: VMState?
    public let process: ProcessResult?
    public let copyResult: CopyResult?
    public let telemetry: GuestMetrics?
    public let snapshots: [SnapshotInfo]?
    public let instances: [InstanceSummary]?
    public let logs: LogResult?
    public let ssh: SSHEndpoint?
    public let progress: CopyProgress?
    public let routes: [LocalRoute]?
    public init(id: UUID, ok: Bool, message: String, text: String? = nil, png: Data? = nil, vm: VMState? = nil, process: ProcessResult? = nil, copyResult: CopyResult? = nil, telemetry: GuestMetrics? = nil, snapshots: [SnapshotInfo]? = nil, instances: [InstanceSummary]? = nil, logs: LogResult? = nil, ssh: SSHEndpoint? = nil, progress: CopyProgress? = nil, routes: [LocalRoute]? = nil) {
        self.id = id; self.ok = ok; self.message = message; self.text = text; self.png = png; self.vm = vm; self.process = process; self.copyResult = copyResult; self.telemetry = telemetry; self.snapshots = snapshots; self.instances = instances; self.logs = logs; self.ssh = ssh; self.progress = progress; self.routes = routes
    }
}
public struct Lease: Codable, Sendable {
    public let session: UUID
    public let expiry: Date
    public init(session: UUID, expiry: Date) { self.session = session; self.expiry = expiry }
}
public struct AuthenticatedRequest: Codable, Sendable {
    public let token: String
    public let command: Command
}
public enum WireError: LocalizedError {
    case invalid, io, tooLarge, revoked, timeout
    public var errorDescription: String? {
        switch self {
        case .invalid: return "Invalid request"
        case .io: return "Secure file or socket operation failed"
        case .tooLarge: return "Transfer exceeds the size limit"
        case .revoked: return "Session expired or revoked"
        case .timeout: return "Guest helper did not answer in time"
        }
    }
}
public enum Bridge {
    public static let maxRequest = 32_768
    public static let maxReply = 16 * 1024 * 1024
    /// Only fixed basenames and freshly generated UUID names may be used. Do not follow links.
    public static func read(_ url: URL, max: Int) throws -> Data {
        let fd = open(url.path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK)
        guard fd >= 0 else { throw WireError.io }; defer { close(fd) }
        var st = stat()
        guard fstat(fd, &st) == 0, (st.st_mode & S_IFMT) == S_IFREG,
              st.st_nlink == 1, st.st_size >= 0, st.st_size <= max else { throw WireError.invalid }
        let handle = FileHandle(fileDescriptor: fd, closeOnDealloc: false)
        guard let data = try handle.read(upToCount: max + 1), data.count <= max else { throw WireError.tooLarge }
        return data
    }
    public static func write<T: Encodable>(_ value: T, to url: URL, max: Int) throws {
        let data = try JSONEncoder().encode(value)
        guard data.count <= max else { throw WireError.tooLarge }
        let tmp = url.deletingLastPathComponent().appendingPathComponent(".tmp-\(UUID().uuidString)")
        let fd = open(tmp.path, O_CREAT | O_EXCL | O_WRONLY | O_NOFOLLOW, 0o600)
        guard fd >= 0 else { throw WireError.io }
        defer { close(fd); _ = unlink(tmp.path) }
        let handle = FileHandle(fileDescriptor: fd, closeOnDealloc: false)
        try handle.write(contentsOf: data); try handle.synchronize()
        // Exclusive destination creation. Never replace a guest-supplied path.
        guard link(tmp.path, url.path) == 0 else { throw WireError.io }
        // Remove temporary hardlink before reader validates the regular file.
        guard unlink(tmp.path) == 0 else { throw WireError.io }
    }
    public static func decode<T: Decodable>(_ type: T.Type, at url: URL, max: Int) throws -> T {
        try JSONDecoder().decode(type, from: read(url, max: max))
    }
    public static func requestURL(_ root: URL, _ id: UUID) -> URL { root.appendingPathComponent("request-\(id.uuidString).json") }
    public static func replyURL(_ root: URL, _ id: UUID) -> URL { root.appendingPathComponent("reply-\(id.uuidString).json") }
    public static func leaseURL(_ root: URL) -> URL { root.appendingPathComponent("lease.json") }
}

/// A finite per-consent immutable mailbox namespace. Slots are never reused.
enum ClipboardSlot {
    enum Kind: String { case counter, encrypted }
    static let maximum: UInt64 = 8192
    static let retained: UInt64 = 64
    static let lookahead: UInt64 = 32
    static let directoryLimit = 512
    static func valid(_ sequence: UInt64) -> Bool { (1...maximum).contains(sequence) }
    static func name(side: ClipboardSide, kind: Kind, sequence: UInt64) -> String? {
        valid(sequence) ? "\(side.rawValue)-\(kind.rawValue)-\(sequence).json" : nil
    }
    static func sequence(name: String, side: ClipboardSide, kind: Kind) -> UInt64? {
        let prefix = "\(side.rawValue)-\(kind.rawValue)-"
        guard name.hasPrefix(prefix), name.hasSuffix(".json"), let value = UInt64(name.dropFirst(prefix.count).dropLast(5)), self.name(side: side, kind: kind, sequence: value) == name else { return nil }
        return value
    }
}

/// Pin a directory inode before a guest can modify its containing share. All
/// operations beneath it use *at syscalls against that descriptor, never paths.
public final class BridgeDirectory: @unchecked Sendable {
    private let fd: Int32
    public init(url: URL) throws {
        fd = open(url.path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW)
        guard fd >= 0 else { throw WireError.io }
    }
    deinit { close(fd) }
    private func checked(_ name: String) throws -> String {
        guard !name.isEmpty, name != ".", name != "..", !name.contains("/"), !name.contains("\0"), name.utf8.count < 150 else { throw WireError.invalid }
        return name
    }
    public func read<T: Decodable>(_ type: T.Type, name: String, max: Int) throws -> T {
        let file = openat(fd, try checked(name), O_RDONLY | O_NOFOLLOW | O_NONBLOCK)
        guard file >= 0 else { throw WireError.io }; defer { close(file) }
        var st = stat()
        guard fstat(file, &st) == 0, (st.st_mode & S_IFMT) == S_IFREG,
              st.st_nlink == 1, st.st_size >= 0, st.st_size <= max else { throw WireError.invalid }
        let handle = FileHandle(fileDescriptor: file, closeOnDealloc: false)
        guard let data = try handle.read(upToCount: max + 1), data.count <= max else { throw WireError.tooLarge }
        return try JSONDecoder().decode(type, from: data)
    }
    public func write<T: Encodable>(_ value: T, name: String, max: Int) throws {
        let dest = try checked(name), data = try JSONEncoder().encode(value), tmp = ".tmp-\(UUID().uuidString)"
        guard data.count <= max else { throw WireError.tooLarge }
        let file = openat(fd, tmp, O_CREAT | O_EXCL | O_WRONLY | O_NOFOLLOW, 0o600)
        guard file >= 0 else { throw WireError.io }
        defer { close(file); _ = unlinkat(fd, tmp, 0) }
        let handle = FileHandle(fileDescriptor: file, closeOnDealloc: false)
        try handle.write(contentsOf: data); try handle.synchronize()
        guard linkat(fd, tmp, fd, dest, 0) == 0 else { throw WireError.io }
        guard unlinkat(fd, tmp, 0) == 0 else { throw WireError.io }
    }
    /// One bounded scan of this already pinned consent directory only. Never probe future, nonexistent slot names.
    private func clipboardNames() -> [String]? {
        // Open the pinned directory itself, not any user-supplied path and not a shared directory-stream offset.
        let listing = openat(fd, ".", O_RDONLY | O_DIRECTORY | O_NOFOLLOW)
        guard listing >= 0 else { return nil }
        var pinned = stat(), opened = stat()
        guard fstat(fd, &pinned) == 0, fstat(listing, &opened) == 0, pinned.st_dev == opened.st_dev, pinned.st_ino == opened.st_ino else { close(listing); return nil }
        guard let directory = fdopendir(listing) else { close(listing); return nil }
        defer { closedir(directory) }
        rewinddir(directory)
        var names: [String] = []
        while true {
            errno = 0
            guard let entry = readdir(directory) else { return errno == 0 ? names : nil }
            guard names.count < ClipboardSlot.directoryLimit else { return nil }
            let length = Int(entry.pointee.d_namlen)
            let name = withUnsafeBytes(of: &entry.pointee.d_name) { bytes in
                length > 0 && length <= bytes.count ? String(bytes: bytes.prefix(length), encoding: .utf8) : nil
            }
            guard let name else { return nil }
            names.append(name)
        }
    }
    /// Typed read: bounded current name scan, exact immutable sequence and still strict inode checks.
    func readClipboardCounters(side: ClipboardSide, after: UInt64) -> [ClipboardCounterRead] {
        guard after <= ClipboardSlot.maximum, let names = clipboardNames() else { return [.invalid] }
        let sequences = names.compactMap { ClipboardSlot.sequence(name: $0, side: side, kind: .counter) }
        let candidates = sequences.filter { $0 >= after && $0 <= after + ClipboardSlot.lookahead }.sorted(by: >)
        var results: [ClipboardCounterRead] = sequences.contains { $0 > after + ClipboardSlot.lookahead } ? [.invalid] : []
        results += candidates.map { readClipboardCounter(side: side, sequence: $0) }
        return results.isEmpty ? [.missing] : results
    }
    private func readClipboardCounter(side: ClipboardSide, sequence: UInt64) -> ClipboardCounterRead {
        guard let name = ClipboardSlot.name(side: side, kind: .counter, sequence: sequence) else { return .invalid }
        let file = openat(fd, name, O_RDONLY | O_NOFOLLOW | O_NONBLOCK)
        guard file >= 0 else { return errno == ENOENT ? .missing : .io }
        defer { close(file) }
        var st = stat()
        guard fstat(file, &st) == 0 else { return .io }
        guard (st.st_mode & S_IFMT) == S_IFREG, st.st_nlink == 1, st.st_size >= 0, st.st_size <= 4096 else { return .invalid }
        do {
            let handle = FileHandle(fileDescriptor: file, closeOnDealloc: false)
            guard let data = try handle.read(upToCount: 4097), data.count <= 4096, data.count == st.st_size else { return .invalid }
            var after = stat()
            guard fstat(file, &after) == 0, after.st_nlink == 1, after.st_size == st.st_size, after.st_ino == st.st_ino else { return .invalid }
            do {
                let counter = try JSONDecoder().decode(ClipboardCounter.self, from: data)
                return counter.sequence == sequence && counter.side == side ? .received(counter) : .invalid
            } catch { return .decode }
        } catch { return .io }
    }
    /// Reuse existing exclusive atomic publication; an immutable name cannot replace an inode.
    func writeClipboardCounter(_ value: ClipboardCounter, side: ClipboardSide) throws {
        guard value.side == side, let name = ClipboardSlot.name(side: side, kind: .counter, sequence: value.sequence) else { throw WireError.invalid }
        try write(value, name: name, max: 4096)
    }
    func writeClipboardCiphertext(_ value: ClipboardCiphertext, side: ClipboardSide, sequence: UInt64) throws {
        guard value.side == side, value.sequence == sequence, let name = ClipboardSlot.name(side: side, kind: .encrypted, sequence: sequence) else { throw WireError.invalid }
        try write(value, name: name, max: 16_384)
    }
    func readClipboardCiphertext(side: ClipboardSide, sequence: UInt64) throws -> ClipboardCiphertext {
        guard let name = ClipboardSlot.name(side: side, kind: .encrypted, sequence: sequence) else { throw WireError.invalid }
        let file = openat(fd, name, O_RDONLY | O_NOFOLLOW | O_NONBLOCK)
        guard file >= 0 else { throw WireError.io }; defer { close(file) }
        var st = stat()
        guard fstat(file, &st) == 0, (st.st_mode & S_IFMT) == S_IFREG, st.st_nlink == 1, st.st_size >= 0, st.st_size <= 16_384 else { throw WireError.invalid }
        let handle = FileHandle(fileDescriptor: file, closeOnDealloc: false)
        guard let data = try handle.read(upToCount: 16_385), data.count <= 16_384, data.count == st.st_size else { throw WireError.invalid }
        var after = stat()
        guard fstat(file, &after) == 0, after.st_nlink == 1, after.st_size == st.st_size, after.st_ino == st.st_ino else { throw WireError.invalid }
        let envelope = try JSONDecoder().decode(ClipboardCiphertext.self, from: data)
        guard envelope.sequence == sequence, envelope.side == side else { throw WireError.invalid }
        return envelope
    }
    func removeClipboardSlot(side: ClipboardSide, kind: ClipboardSlot.Kind, sequence: UInt64) {
        if let name = ClipboardSlot.name(side: side, kind: kind, sequence: sequence) { remove(name) }
    }
    /// No recursive delete or arbitrary names; a hostile oversized directory fails closed.
    public func removeClipboardSlots(side: ClipboardSide) {
        guard let names = clipboardNames() else { return }
        for name in names where ClipboardSlot.sequence(name: name, side: side, kind: .counter) != nil || ClipboardSlot.sequence(name: name, side: side, kind: .encrypted) != nil { remove(name) }
    }
    public func remove(_ name: String) { if let safe = try? checked(name) { _ = unlinkat(fd, safe, 0) } }
}
