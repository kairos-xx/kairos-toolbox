import AppKit
import CryptoKit
import Foundation

/// Separate clipboard-only channel. Public keys and counters may cross the pinned bridge; plaintext never does.
public struct ClipboardOffer: Codable, Equatable, Sendable {
    public let scope: ClipboardScope
    public let publicKey: Data
    public init(scope: ClipboardScope, publicKey: Data) { self.scope = scope; self.publicKey = publicKey }
}
public struct ClipboardAcceptance: Codable, Equatable, Sendable {
    public let scope: ClipboardScope
    public let publicKey: Data
    public init(scope: ClipboardScope, publicKey: Data) { self.scope = scope; self.publicKey = publicKey }
}
public enum ClipboardSide: String, Codable, Sendable { case host, guest; public var other: Self { self == .host ? .guest : .host } }
/// Authenticated monotonic heartbeat; peer wall-clock values never determine liveness.
public struct ClipboardCounter: Codable, Sendable {
    public let scope: ClipboardScope
    public let side: ClipboardSide
    public let sequence: UInt64
    public let generation: UInt64
    public let seenRemote: UInt64
    public let transferSequence: UInt64
    public let authentication: Data
    private static func metadata(scope: ClipboardScope, side: ClipboardSide, sequence: UInt64, generation: UInt64, seenRemote: UInt64, transferSequence: UInt64) -> Data {
        Data("lorybird-clipboard-counter-v3|\(scope.instance)|\(scope.session)|\(scope.nonce)|\(side.rawValue)|\(sequence)|\(generation)|\(seenRemote)|\(transferSequence)".utf8)
    }
    public init(scope: ClipboardScope, side: ClipboardSide, sequence: UInt64, generation: UInt64, seenRemote: UInt64, transferSequence: UInt64 = 0, key: SymmetricKey) throws {
        guard ClipboardSlot.valid(sequence), transferSequence == 0 || transferSequence <= sequence else { throw WireError.invalid }
        self.scope = scope
        self.side = side
        self.sequence = sequence
        self.generation = generation
        self.seenRemote = seenRemote
        self.transferSequence = transferSequence
        authentication = Data(HMAC<SHA256>.authenticationCode(for: Self.metadata(scope: scope, side: side, sequence: sequence, generation: generation, seenRemote: seenRemote, transferSequence: transferSequence), using: key))
    }
    public func valid(scope expected: ClipboardScope, side expectedSide: ClipboardSide, key: SymmetricKey) -> Bool {
        guard scope == expected, side == expectedSide, ClipboardSlot.valid(sequence), transferSequence <= sequence, authentication.count == 32 else { return false }
        let metadata = Self.metadata(scope: scope, side: side, sequence: sequence, generation: generation, seenRemote: seenRemote, transferSequence: transferSequence)
        return HMAC<SHA256>.isValidAuthenticationCode(authentication, authenticating: metadata, using: key)
    }
}

/// Value-only liveness admission. A replay, invalid MAC, or wrong session cannot refresh the lease.
public struct ClipboardHeartbeatState: Sendable {
    public private(set) var sequence: UInt64 = 0
    private var lastFresh: Duration = .zero
    public init() {}
    public var ready: Bool { sequence > 0 }
    public mutating func observe(_ counter: ClipboardCounter, scope: ClipboardScope, side: ClipboardSide, key: SymmetricKey, elapsed: Duration) -> Bool {
        guard live(elapsed: elapsed), counter.sequence > sequence, counter.valid(scope: scope, side: side, key: key) else { return false }
        sequence = counter.sequence
        lastFresh = elapsed
        return true
    }
    public func live(elapsed: Duration) -> Bool {
        elapsed >= lastFresh && elapsed - lastFresh <= .seconds(8)
    }
}

/// Coarse typed outcomes for an authenticated-counter read, with no error details.
enum ClipboardCounterRead { case missing, io, invalid, decode, received(ClipboardCounter) }

/// Aggregate only; no clipboard text, generation, identifiers, path, key or payload.
struct ClipboardHeartbeatDiagnostics {
    private var fresh = 0, duplicate = 0, missing = 0, io = 0, invalid = 0, decode = 0, rejected = 0
    private var lastTick: Duration = .zero, lastFresh: Duration = .zero, maxGap: Duration = .zero
    mutating func tick(_ elapsed: Duration) {
        maxGap = max(maxGap, elapsed - lastTick)
        lastTick = elapsed
    }
    mutating func observe(_ result: ClipboardCounterRead, heartbeat: inout ClipboardHeartbeatState, scope: ClipboardScope, side: ClipboardSide, key: SymmetricKey, elapsed: Duration) -> ClipboardCounter? {
        switch result {
        case .missing: missing = min(9999, missing + 1)
        case .io: io = min(9999, io + 1)
        case .invalid: invalid = min(9999, invalid + 1)
        case .decode: decode = min(9999, decode + 1)
        case .received(let remote):
            guard remote.valid(scope: scope, side: side, key: key) else { rejected = min(9999, rejected + 1); return nil }
            guard remote.sequence > heartbeat.sequence else { duplicate = min(9999, duplicate + 1); return nil }
            guard heartbeat.observe(remote, scope: scope, side: side, key: key, elapsed: elapsed) else { rejected = min(9999, rejected + 1); return nil }
            fresh = min(9999, fresh + 1); lastFresh = elapsed
            return remote
        }
        return nil
    }
    func summary(local: UInt64, remote: UInt64, elapsed: Duration) -> String {
        // Whole milliseconds, clamped to 30 minutes, prevent unbounded diagnostic strings.
        func ms(_ value: Duration) -> Int64 {
            let parts = min(max(.zero, value), .seconds(1800)).components
            return parts.seconds * 1000 + parts.attoseconds / 1_000_000_000_000_000
        }
        return "local=\(local) remote=\(remote) fresh=\(fresh) duplicate=\(duplicate) missing=\(missing) io=\(io) invalid=\(invalid) decode=\(decode) rejected=\(rejected) ageMS=\(ms(elapsed - lastFresh)) maxGapMS=\(ms(maxGap))"
    }
}
private struct ClipboardHeartbeatTimeout: Error { let summary: String }

/// Fixed diagnostics expose no payload, path, key material, or arbitrary error description.
public enum ClipboardFailure {
    public static func label(_ error: Error) -> String {
        if let timeout = error as? ClipboardHeartbeatTimeout { return "Peer heartbeat timed out (\(timeout.summary))" }
        switch error as? WireError {
        case .timeout: return "Peer heartbeat timed out"
        case .revoked: return "Session expired or revoked"
        case .io: return "Clipboard bridge operation failed"
        case .invalid: return "Clipboard session data invalid"
        case .tooLarge: return "Clipboard value exceeds limit"
        case nil: return "Clipboard protocol operation failed"
        }
    }
}
public struct ClipboardCiphertext: Codable, Sendable {
    public let scope: ClipboardScope
    public let side: ClipboardSide
    public let source: UInt64
    public let destination: UInt64
    public let sequence: UInt64
    public let sealed: Data
    private var aad: Data { Data("lorybird-clipboard-v2|\(scope.instance)|\(scope.session)|\(scope.nonce)|\(side.rawValue)|\(source)|\(destination)|\(sequence)".utf8) }
    public init(transfer: ClipboardTransfer, side: ClipboardSide, sequence: UInt64, key: SymmetricKey) throws {
        guard ClipboardSlot.valid(sequence) else { throw WireError.invalid }
        guard transfer.validText else { throw WireError.tooLarge }
        scope = transfer.scope; self.side = side; self.sequence = sequence; source = transfer.sourceGeneration; destination = transfer.destinationGeneration
        let metadata = Data("lorybird-clipboard-v2|\(scope.instance)|\(scope.session)|\(scope.nonce)|\(side.rawValue)|\(source)|\(destination)|\(sequence)".utf8)
        guard let combined = try AES.GCM.seal(Data(transfer.text.utf8), using: key, authenticating: metadata).combined else { throw WireError.io }
        sealed = combined
    }
    public func open(key: SymmetricKey) throws -> ClipboardTransfer {
        guard sealed.count <= 4_096 + 28 else { throw WireError.tooLarge }
        let data = try AES.GCM.open(AES.GCM.SealedBox(combined: sealed), using: key, authenticating: aad)
        guard let text = String(data: data, encoding: .utf8), !text.isEmpty, data.count <= 4_096 else { throw WireError.invalid }
        return ClipboardTransfer(scope: scope, sourceGeneration: source, destinationGeneration: destination, text: text)
    }
}
public enum ClipboardKeyAgreement {
    public static func key(privateKey: Curve25519.KeyAgreement.PrivateKey, peer: Data, scope: ClipboardScope) throws -> SymmetricKey {
        let secret = try privateKey.sharedSecretFromKeyAgreement(with: Curve25519.KeyAgreement.PublicKey(rawRepresentation: peer))
        return secret.hkdfDerivedSymmetricKey(using: SHA256.self, salt: Data(scope.nonce.uuidString.utf8), sharedInfo: Data("Lorybird clipboard-only v1".utf8), outputByteCount: 32)
    }
}

/// Authenticated per-session encrypted mailbox. Only runs after both explicit consents; no shell/input/file operations.
/// The symmetric/private keys stay in memory and disappear at process/session end. No clipboard payload logging.
@MainActor public final class ClipboardPeer {
    private let bridge: BridgeDirectory
    private let scope: ClipboardScope
    private let side: ClipboardSide
    private let key: SymmetricKey
    private var policy = ClipboardSharingPolicy()
    private var remoteBaseline: UInt64?
    private var lastSeenRemote: UInt64 = 0
    private var lastSent: UInt64 = 0
    private var pendingSlot: UInt64 = 0
    private var supersededSlot: UInt64 = 0
    private var remoteSlot: UInt64 = 0
    private var heartbeat = ClipboardHeartbeatState()
    private var diagnostics = ClipboardHeartbeatDiagnostics()
    private var sequence: UInt64 = 0
    private let origin = ContinuousClock().now
    private var lastPublish: Duration = .zero
    private var lastPublishedGeneration: UInt64?
    private var lastPublishedAcknowledgement: UInt64 = 0
    private var lastPublishedTransfer: UInt64 = 0
    private var live = true
    public private(set) var ready = false
    public init(bridge: BridgeDirectory, scope: ClipboardScope, side: ClipboardSide, key: SymmetricKey) throws {
        self.bridge = bridge; self.scope = scope; self.side = side; self.key = key
        guard let baseline = UInt64(exactly: NSPasteboard.general.changeCount), try bridge.read(ClipboardScope.self, name: "clipboard-active.json", max: 4096) == scope,
              policy.activate(scope, ownerAccepted: true, guestAccepted: true, baseline: baseline, now: Date()) else { throw WireError.revoked }
        try publish(baseline, elapsed: .zero)
    }
    private func authorized() -> Bool {
        live && scope.valid(at: Date()) && (try? bridge.read(ClipboardScope.self, name: "clipboard-active.json", max: 4096)) == scope
    }
    private func publish(_ generation: UInt64, elapsed: Duration) throws {
        guard authorized(), sequence < ClipboardSlot.maximum else { throw WireError.revoked }
        sequence += 1
        let counter = try ClipboardCounter(scope: scope, side: side, sequence: sequence, generation: generation, seenRemote: lastSeenRemote, transferSequence: pendingSlot, key: key)
        try bridge.writeClipboardCounter(counter, side: side)
        // Never retire a still-advertised payload before the replacement counter commits.
        if supersededSlot > 0 { bridge.removeClipboardSlot(side: side, kind: .encrypted, sequence: supersededSlot); supersededSlot = 0 }
        if sequence > ClipboardSlot.retained { bridge.removeClipboardSlot(side: side, kind: .counter, sequence: sequence - ClipboardSlot.retained) }
        lastPublish = elapsed
        lastPublishedGeneration = generation
        lastPublishedAcknowledgement = lastSeenRemote
        lastPublishedTransfer = pendingSlot
    }
    public func stop() { live = false; ready = false; policy.revoke(); bridge.removeClipboardSlots(side: side) }
    public func tick() throws {
        guard authorized() else { throw WireError.revoked }
        let now = Date(), elapsed = origin.duration(to: ContinuousClock().now), pasteboard = NSPasteboard.general
        guard let local = UInt64(exactly: pasteboard.changeCount) else { throw WireError.invalid }
        let previouslyReady = ready
        diagnostics.tick(elapsed)
        guard heartbeat.live(elapsed: elapsed) else { ready = false; throw ClipboardHeartbeatTimeout(summary: diagnostics.summary(local: sequence, remote: heartbeat.sequence, elapsed: elapsed)) }
        for result in bridge.readClipboardCounters(side: side.other, after: heartbeat.sequence) {
            if let remote = diagnostics.observe(result, heartbeat: &heartbeat, scope: scope, side: side.other, key: key, elapsed: elapsed) {
                remoteBaseline = remote.generation
                remoteSlot = remote.transferSequence
                ready = true
                if lastSent > 0, remote.seenRemote >= lastSent { bridge.removeClipboardSlot(side: side, kind: .encrypted, sequence: pendingSlot); lastSent = 0; pendingSlot = 0 }
                break
            }
        }
        guard heartbeat.live(elapsed: elapsed) else { ready = false; throw ClipboardHeartbeatTimeout(summary: diagnostics.summary(local: sequence, remote: heartbeat.sequence, elapsed: elapsed)) }
        // Until both live peers have acknowledged baseline counters, record only generation
        // changes, never clipboard text. The ON state begins with this fresh baseline.
        if policy.observeLocal(local, now: now, peerReady: previouslyReady && ready),
           let destination = remoteBaseline, let text = pasteboard.string(forType: .string), !text.isEmpty, text.utf8.count <= 4_096,
           UInt64(exactly: pasteboard.changeCount) == local, authorized() {
            let transfer = ClipboardTransfer(scope: scope, sourceGeneration: local, destinationGeneration: destination, text: text)
            guard sequence < ClipboardSlot.maximum else { throw WireError.revoked }
            let nextSlot = sequence + 1
            let encrypted = try ClipboardCiphertext(transfer: transfer, side: side, sequence: nextSlot, key: key)
            try bridge.writeClipboardCiphertext(encrypted, side: side, sequence: nextSlot)
            supersededSlot = pendingSlot
            pendingSlot = nextSlot; lastSent = local
        }
        if ready,
           remoteSlot > 0,
           let envelope = try? bridge.readClipboardCiphertext(side: side.other, sequence: remoteSlot),
           envelope.scope == scope, envelope.side == side.other, envelope.sequence == remoteSlot, envelope.source > lastSeenRemote {
            let transfer = try envelope.open(key: key); lastSeenRemote = envelope.source
            if let current = UInt64(exactly: pasteboard.changeCount), policy.admit(transfer, actualLocal: current, now: now) == .apply && authorized(),
               UInt64(exactly: pasteboard.changeCount) == current {
                pasteboard.clearContents()
                guard pasteboard.setString(transfer.text, forType: .string), let written = UInt64(exactly: pasteboard.changeCount),
                      policy.recordApplied(transfer, actualLocalBefore: current, newLocal: written, now: now) else { throw WireError.io }
                _ = policy.observeLocal(written, now: now) // Suppress echo.
            }
        }
        if elapsed - lastPublish >= .seconds(1) || lastPublishedGeneration != policy.localGeneration || lastPublishedAcknowledgement != lastSeenRemote || lastPublishedTransfer != pendingSlot {
            try publish(policy.localGeneration, elapsed: elapsed)
        }
    }
}
