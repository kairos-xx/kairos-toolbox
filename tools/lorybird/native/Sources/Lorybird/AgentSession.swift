import Foundation
import Darwin
import Security
import LorybirdProtocol

/// One explicitly authorized, short-lived, peer-UID-bound Unix-domain service.
/// No TCP endpoint, shell, host desktop capture or event injection exists here.
final class AgentSession: @unchecked Sendable {
    let id = UUID()
    let endpoint: URL
    let descriptor: URL
    let guestDirectory: URL?
    private(set) var expiry: Date
    let vmID: UUID?
    let enrollmentOffer: GuestEnrollmentOffer?
    private var enrollmentActivated = false
    private var enrollmentTimeline: GuestEnrollmentTimeline?
    private var enrollmentActivation: GuestEnrollmentActivation?
    var enrollmentAcceptedByOwner: Bool { enrollmentActivated }
    private let token: String
    private let bridge: BridgeDirectory?
    private let management: (@Sendable (Command) -> Reply)?
    private let privateDir: URL
    private let lock = NSLock()
    private var listening: Int32 = -1
    private var currentClient: Int32 = -1
    private var revoked = false
    private var ownerSuspended = false
    private var ownerFence: GuestConsoleFence?
    private var handled = Set<UUID>()
    private var guestInFlight = false
    private var verifiedShutdownAllowed = false
    private var sealedForVerifiedShutdown = false
    private var verifiedShutdownReady = false
    private var verifiedShutdownRequested = false
    var canSealForVerifiedShutdown: Bool {
        lock.lock(); defer { lock.unlock() }; return verifiedShutdownAllowed && !revoked && !ownerSuspended && !sealedForVerifiedShutdown && Date() < expiry
    }
    private let queue = DispatchQueue(label: "local.lorybird.session")
    struct ConnectionInfo: Codable {
        let socket: String; let token: String; let session: UUID; let expiry: Date; let vmID: UUID?
    }
    init(bridgeRoot: URL? = nil, vmID: UUID? = nil, management: (@Sendable (Command) -> Reply)? = nil, pendingEnrollment: Bool = false) throws {
        guard (bridgeRoot == nil) == (vmID == nil) else { throw WireError.invalid }
        self.vmID = vmID
        guard !pendingEnrollment || (bridgeRoot != nil && vmID != nil && management == nil) else { throw WireError.invalid }
        let now = Date()
        if pendingEnrollment, let vmID {
            let offer = GuestEnrollmentOffer(session: id, instance: vmID, expiry: now.addingTimeInterval(GuestEnrollmentOffer.preparationSeconds))
            enrollmentOffer = offer; enrollmentTimeline = GuestEnrollmentTimeline(offer: offer, now: now, uptime: ProcessInfo.processInfo.systemUptime)
            guard enrollmentTimeline != nil else { throw WireError.invalid }
        } else { enrollmentOffer = nil }
        enrollmentActivated = !pendingEnrollment
        guard (bridgeRoot == nil) != (management == nil) else { throw WireError.invalid }
        self.management = management
        expiry = Date().addingTimeInterval(30 * 60)
        privateDir = FileManager.default.temporaryDirectory.appendingPathComponent("lory-\(id.uuidString.prefix(12))", isDirectory: true)
        endpoint = privateDir.appendingPathComponent("rpc.sock")
        descriptor = privateDir.appendingPathComponent("session.json")
        guestDirectory = bridgeRoot?.appendingPathComponent(id.uuidString, isDirectory: true)
        var random = [UInt8](repeating: 0, count: 32)
        guard SecRandomCopyBytes(kSecRandomDefault, random.count, &random) == errSecSuccess else { throw WireError.io }
        token = random.map { String(format: "%02x", $0) }.joined()
        guard mkdir(privateDir.path, 0o700) == 0 else { throw WireError.io }
        do {
            if let guestDirectory {
                guard mkdir(guestDirectory.path, 0o700) == 0 else { throw WireError.io }
                bridge = try BridgeDirectory(url: guestDirectory)
                if let enrollmentOffer { try bridge?.write(enrollmentOffer, name: "offer.json", max: Bridge.maxRequest) }
                else { try bridge?.write(Lease(session: id, expiry: expiry), name: "lease.json", max: Bridge.maxRequest) }
            } else { bridge = nil }
            if !pendingEnrollment { try writeDescriptor() }
        } catch { if let guestDirectory { _ = unlink(Bridge.leaseURL(guestDirectory).path); _ = unlink(guestDirectory.appendingPathComponent("offer.json").path); _ = rmdir(guestDirectory.path) }; _ = unlink(descriptor.path); _ = rmdir(privateDir.path); throw error }

    }
    private func writeDescriptor() throws {
        try Bridge.write(ConnectionInfo(socket: endpoint.path, token: token, session: id, expiry: expiry, vmID: vmID), to: descriptor, max: Bridge.maxRequest)
    }
    var enrollmentReviewDeadline: Date? {
        lock.lock(); defer { lock.unlock() }; return enrollmentTimeline?.review?.expiry
    }
    func pendingEnrollmentLive() -> Bool {
        lock.lock(); defer { lock.unlock() }
        return !revoked && !enrollmentActivated && enrollmentTimeline?.live(now: Date(), uptime: ProcessInfo.processInfo.systemUptime) == true
    }
    /// Observe only while the host's preparation clock is live. A frozen receipt cannot change or renew.
    func observeEnrollment() throws {
        lock.lock(); defer { lock.unlock() }
        guard !revoked, !enrollmentActivated, let bridge, let offer = enrollmentOffer,
              let timeline = enrollmentTimeline, timeline.live(now: Date(), uptime: ProcessInfo.processInfo.systemUptime),
              try bridge.read(GuestEnrollmentOffer.self, name: "offer.json", max: Bridge.maxRequest) == offer else { throw WireError.revoked }
        if let frozen = timeline.review {
            guard try bridge.read(GuestEnrollmentAcceptance.self, name: "accepted.json", max: Bridge.maxRequest) == frozen.acceptance,
                  try bridge.read(GuestEnrollmentReview.self, name: "review.json", max: Bridge.maxRequest) == frozen else { throw WireError.invalid }
            return
        }
        guard let acceptance = try? bridge.read(GuestEnrollmentAcceptance.self, name: "accepted.json", max: Bridge.maxRequest) else { return }
        var next = timeline
        guard let review = next.observe(acceptance, now: Date(), uptime: ProcessInfo.processInfo.systemUptime) else { throw WireError.invalid }
        try bridge.write(review, name: "review.json", max: Bridge.maxRequest)
        enrollmentTimeline = next
    }
    func enrollmentAcceptance() throws -> GuestEnrollmentAcceptance {
        lock.lock(); defer { lock.unlock() }
        guard !revoked, !enrollmentActivated, let bridge, let timeline = enrollmentTimeline, let review = timeline.review,
              timeline.live(now: Date(), uptime: ProcessInfo.processInfo.systemUptime),
              try bridge.read(GuestEnrollmentOffer.self, name: "offer.json", max: Bridge.maxRequest) == review.acceptance.offer,
              try bridge.read(GuestEnrollmentAcceptance.self, name: "accepted.json", max: Bridge.maxRequest) == review.acceptance,
              try bridge.read(GuestEnrollmentReview.self, name: "review.json", max: Bridge.maxRequest) == review else { throw WireError.revoked }
        return review.acceptance
    }
    func activateEnrollment(_ expected: GuestEnrollmentAcceptance, currentInstance: UUID, consoleReleased: Bool, ownerConfirmed: Bool) throws {
        do {
            lock.lock(); defer { lock.unlock() }
            guard !revoked, !enrollmentActivated, let bridge, var timeline = enrollmentTimeline, let review = timeline.review,
                  try bridge.read(GuestEnrollmentOffer.self, name: "offer.json", max: Bridge.maxRequest) == review.acceptance.offer,
                  try bridge.read(GuestEnrollmentAcceptance.self, name: "accepted.json", max: Bridge.maxRequest) == expected,
                  try bridge.read(GuestEnrollmentReview.self, name: "review.json", max: Bridge.maxRequest) == review,
                  let activation = timeline.activate(acceptance: expected, currentInstance: currentInstance, ownerConfirmed: ownerConfirmed, consoleReleased: consoleReleased, now: Date(), uptime: ProcessInfo.processInfo.systemUptime) else { throw WireError.revoked }
            try bridge.write(activation, name: "activation.json", max: Bridge.maxRequest)
            try bridge.write(Lease(session: id, expiry: activation.expiry), name: "lease.json", max: Bridge.maxRequest)
            expiry = activation.expiry; enrollmentTimeline = timeline; enrollmentActivation = activation
            enrollmentActivated = true; verifiedShutdownAllowed = expected.allowVerifiedShutdown == true
        } catch { if ownerConfirmed && consoleReleased { revoke() }; throw error }
    }
    func completeEnrollment() throws -> Bool {
        guard let bridge, let activation = enrollmentActivation, enrollmentActivated, isCurrent() else { throw WireError.revoked }
        guard let ready = try? bridge.read(GuestEnrollmentReady.self, name: "ready.json", max: Bridge.maxRequest) else { return false }
        guard ready.matches(activation), try bridge.read(GuestEnrollmentActivation.self, name: "activation.json", max: Bridge.maxRequest) == activation,
              activation.matches(activation.review, lease: try bridge.read(Lease.self, name: "lease.json", max: Bridge.maxRequest)) else { throw WireError.invalid }
        do { try writeDescriptor(); try start(); bridge.remove("offer.json"); bridge.remove("accepted.json"); bridge.remove("review.json"); bridge.remove("activation.json"); bridge.remove("ready.json"); return true }
        catch { revoke(); throw error }
    }
    func start() throws {
        guard enrollmentActivated else { throw WireError.revoked }
        let fd = socket(AF_UNIX, SOCK_STREAM, 0)
        guard fd >= 0 else { revoke(); throw WireError.io }
        var addr = sockaddr_un(); addr.sun_family = sa_family_t(AF_UNIX)
        let bytes = Array(endpoint.path.utf8CString)
        guard bytes.count <= MemoryLayout.size(ofValue: addr.sun_path) else { close(fd); revoke(); throw WireError.invalid }
        withUnsafeMutableBytes(of: &addr.sun_path) { $0.copyBytes(from: bytes.map { UInt8(bitPattern: $0) }) }
        addr.sun_len = UInt8(MemoryLayout<sockaddr_un>.size)
        let bound = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(fd, $0, socklen_t(MemoryLayout<sockaddr_un>.size)) }
        }
        guard bound == 0, chmod(endpoint.path, 0o600) == 0, listen(fd, 4) == 0 else { close(fd); revoke(); throw WireError.io }
        lock.lock(); listening = fd; lock.unlock()
        queue.async { [weak self] in self?.serve(fd) }
        DispatchQueue.global().asyncAfter(deadline: .now() + 30 * 60) { [weak self] in self?.revoke() }
    }
    private func isCurrent() -> Bool { lock.lock(); defer { lock.unlock() }; return !revoked && !ownerSuspended && enrollmentActivated && Date() < expiry }
    private func transportCurrent() -> Bool { lock.lock(); defer { lock.unlock() }; return !revoked && enrollmentActivated && Date() < expiry }
    func sealForVerifiedShutdown(instance: UUID) throws {
        lock.lock(); defer { lock.unlock() }
        guard management == nil, verifiedShutdownAllowed, !sealedForVerifiedShutdown, !revoked, !ownerSuspended, enrollmentActivated, Date() < expiry, vmID == instance, !guestInFlight else { throw WireError.revoked }
        sealedForVerifiedShutdown = true
    }
    func markVerifiedForShutdown(instance: UUID) throws {
        lock.lock(); defer { lock.unlock() }
        guard sealedForVerifiedShutdown, !verifiedShutdownReady, !verifiedShutdownRequested, !revoked, !guestInFlight, vmID == instance, Date() < expiry else { throw WireError.revoked }
        verifiedShutdownReady = true
    }
    func suspendForOwner(instance: UUID) throws {
        lock.lock(); defer { lock.unlock() }
        guard management == nil, !sealedForVerifiedShutdown, !revoked, !ownerSuspended, enrollmentActivated, Date() < expiry, vmID == instance, !guestInFlight, let bridge else { throw WireError.revoked }
        let fence = GuestConsoleFence(session: id, instance: instance)
        try bridge.write(fence, name: "owner-fence.json", max: 4096)
        ownerFence = fence; ownerSuspended = true
    }
    func ownerFenceAcknowledged(instance: UUID) -> Bool {
        lock.lock(); defer { lock.unlock() }
        guard !revoked, ownerSuspended, vmID == instance, !guestInFlight, Date() < expiry, let bridge else { return false }
        guard let expected = ownerFence else { return false }
        return (try? bridge.read(GuestConsoleFence.self, name: "owner-fence-ack.json", max: 4096)) == expected
    }
    func resumeAfterOwner(instance: UUID) throws {
        lock.lock(); defer { lock.unlock() }
        guard management == nil, !revoked, ownerSuspended, enrollmentActivated, Date() < expiry, vmID == instance, !guestInFlight, let bridge,
              let ownerFence, try bridge.read(GuestConsoleFence.self, name: "owner-fence.json", max: 4096) == ownerFence else { throw WireError.revoked }
        bridge.remove("owner-fence.json"); bridge.remove("owner-fence-ack.json"); self.ownerFence = nil; ownerSuspended = false
    }
    func shutdownFinalizerReady(command: UUID, instance: UUID) -> Bool {
        lock.lock(); defer { lock.unlock() }
        guard sealedForVerifiedShutdown, verifiedShutdownRequested, !revoked, vmID == instance, let bridge,
              let intent = try? bridge.read(VerifiedShutdownIntent.self, name: "shutdown-intent.json", max: 4096),
              intent.valid(session: id, instance: instance, command: command, now: Date()),
              (try? bridge.read(VerifiedShutdownIntent.self, name: "shutdown-claimed.json", max: 4096)) == intent else { return false }
        return (try? bridge.read(VerifiedShutdownIntent.self, name: "shutdown-finalizer-ready.json", max: 4096)) == intent
    }
    func revoke() {
        lock.lock()
        if revoked { lock.unlock(); return }
        revoked = true; enrollmentTimeline?.revoke(); let server = listening; listening = -1; let client = currentClient
        // Deleting the lease precedes closing the socket; guest checks the lease again before acting.
        bridge?.remove("lease.json"); bridge?.remove("owner-fence.json"); bridge?.remove("owner-fence-ack.json"); bridge?.remove("offer.json"); bridge?.remove("accepted.json"); bridge?.remove("review.json"); bridge?.remove("activation.json"); bridge?.remove("ready.json"); bridge?.remove("shutdown-intent.json"); bridge?.remove("shutdown-claimed.json"); bridge?.remove("shutdown-finalizer-ready.json")
        if client >= 0 { _ = shutdown(client, SHUT_RDWR) }
        if server >= 0 { _ = shutdown(server, SHUT_RDWR); close(server) }
        lock.unlock()
        _ = unlink(endpoint.path); _ = unlink(descriptor.path); _ = rmdir(privateDir.path)
        // Preserve unconsumed shared guest files for explicit recovery; never recursively delete guest-controlled paths.
    }
    deinit { revoke() }
    private func serve(_ fd: Int32) {
        while transportCurrent() {
            let client = accept(fd, nil, nil)
            if client < 0 { break }
            lock.lock()
            if revoked { lock.unlock(); close(client); break }
            currentClient = client; lock.unlock()
            handle(client)
            lock.lock(); currentClient = -1; lock.unlock(); close(client)
        }
        revoke()
    }
    private func handle(_ fd: Int32) {
        var uid: uid_t = 0, gid: gid_t = 0
        guard getpeereid(fd, &uid, &gid) == 0, uid == geteuid(), isCurrent() else { return }
        var timeout = timeval(tv_sec: 5, tv_usec: 0), noSignal: Int32 = 1
        _ = setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, socklen_t(MemoryLayout<timeval>.size))
        _ = setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, socklen_t(MemoryLayout<timeval>.size))
        _ = setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &noSignal, socklen_t(MemoryLayout<Int32>.size))
        var buffer = Data(), chunk = [UInt8](repeating: 0, count: 4096), terminated = false
        while buffer.count < Bridge.maxRequest {
            let count = recv(fd, &chunk, min(chunk.count, Bridge.maxRequest - buffer.count), 0)
            guard count > 0 else { return }
            buffer.append(contentsOf: chunk.prefix(count))
            if let end = buffer.firstIndex(of: 10) {
                guard end == buffer.count - 1 else { return }; buffer.removeLast(); terminated = true; break
            }
        }
        guard terminated, let request = try? JSONDecoder().decode(AuthenticatedRequest.self, from: buffer),
              equalToken(request.token), request.command.session == id, isCurrent() else { return }
        do {
            try request.command.validate()
            try remember(request.command.id)
            let result: Reply
            if let management { result = management(request.command) } else { result = try exchange(request.command, client: fd) }
            guard isCurrent() else { return }
            try sendReply(result, fd: fd)
        } catch {
            try? sendReply(Reply(id: request.command.id, ok: false, message: error.localizedDescription), fd: fd)
        }
    }
    private func equalToken(_ supplied: String) -> Bool {
        let a = Array(token.utf8), b = Array(supplied.utf8)
        guard a.count == b.count else { return false }
        return zip(a, b).reduce(UInt8(0)) { $0 | ($1.0 ^ $1.1) } == 0
    }
    private func remember(_ commandID: UUID) throws {
        lock.lock(); defer { lock.unlock() }
        guard !revoked, !ownerSuspended, Date() < expiry, handled.count < 4096, handled.insert(commandID).inserted else { throw WireError.invalid }
    }
    /// Owner-visible menu action uses the exact same guest lease, validation, and exchange.
    /// No new endpoint and no bypass of the guest-local helper.
    func ownerExchange(_ command: Command) throws -> Reply {
        guard management == nil, command.session == id, isCurrent() else { throw WireError.revoked }
        try command.validate(); try remember(command.id)
        return try exchange(command, client: nil)
    }
    private func exchange(_ command: Command, client: Int32?) throws -> Reply {
        guard let bridge, let guestDirectory else { throw WireError.invalid }
        guard let vmID, let target = command.target, target.lowercased() == vmID.uuidString.lowercased() || target.lowercased() == String(vmID.uuidString.prefix(8)).lowercased() else { throw WireError.invalid }
        guard ![Command.Operation.configure, .create, .start, .stop, .share, .authorizeGuest, .snapshot, .list, .stopAll, .forceStopAll, .select, .restart, .pause, .resume, .expose].contains(command.operation) else { throw WireError.invalid }
        let request = Bridge.requestURL(guestDirectory, command.id).lastPathComponent, reply = Bridge.replyURL(guestDirectory, command.id).lastPathComponent
        lock.lock()
        guard !revoked, !ownerSuspended, Date() < expiry, !guestInFlight else { lock.unlock(); throw WireError.invalid }
        let fixedVerification = command.operation == .run && command.run?.argv == ["/Library/Frameworks/Python.framework/Versions/3.13/bin/python3.13", "provision/verify_vm1.py"]
        let finalOperation = sealedForVerifiedShutdown && client == nil && !verifiedShutdownRequested && ((!verifiedShutdownReady && fixedVerification) || (verifiedShutdownReady && command.operation == .verifiedShutdown))
        guard (!sealedForVerifiedShutdown && command.operation != .verifiedShutdown) || finalOperation else { lock.unlock(); throw WireError.revoked }
        if command.operation == .verifiedShutdown { verifiedShutdownRequested = true }
        guestInFlight = true; lock.unlock()
        defer { lock.lock(); guestInFlight = false; lock.unlock() }
        try bridge.write(command, name: request, max: Bridge.maxRequest)
        defer { bridge.remove(request); bridge.remove(reply) }
        var sequence = 0
        let deadline = Date().addingTimeInterval(Double(command.operation == .copy ? (command.copy?.timeoutSeconds ?? 120) + 5 : (command.run?.timeoutSeconds ?? 7) + 5))
        while Date() < deadline {
            guard isCurrent() else { throw WireError.revoked }
            if command.operation == .copy, sequence < 1300 {
                let progressName = "progress-\(command.id.uuidString)-\(sequence).json"
                if let progress = try? bridge.read(CopyProgress.self, name: progressName, max: 4096) {
                    if let client { try sendReply(Reply(id: command.id, ok: true, message: "Transfer progress", progress: progress), fd: client) }
                    bridge.remove(progressName); sequence += 1
                    continue
                }
            }
            if let response = try? bridge.read(Reply.self, name: reply, max: Bridge.maxReply), response.id == command.id { return response }
            Thread.sleep(forTimeInterval: 0.05)
        }
        throw WireError.timeout
    }
    private func sendReply(_ value: Reply, fd: Int32) throws {
        var data = try JSONEncoder().encode(value); data.append(10)
        guard data.count <= Bridge.maxReply else { throw WireError.tooLarge }
        try data.withUnsafeBytes { bytes in
            guard let start = bytes.baseAddress else { throw WireError.io }
            var sent = 0
            while sent < bytes.count {
                guard isCurrent() else { throw WireError.revoked }
                let size = send(fd, start.advanced(by: sent), bytes.count - sent, 0)
                guard size > 0 else { throw WireError.io }; sent += size
            }
        }
    }
}
