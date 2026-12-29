import Foundation

/// Value-only admission policy for an explicit clipboard-only enrollment. No pasteboard access here.
public struct ClipboardScope: Codable, Equatable, Sendable {
    public let instance: UUID
    public let session: UUID
    public let nonce: UUID
    public let expiry: Date
    public init(instance: UUID, session: UUID, nonce: UUID, expiry: Date) {
        self.instance = instance; self.session = session; self.nonce = nonce; self.expiry = expiry
    }
    public func valid(at now: Date) -> Bool { expiry > now && expiry.timeIntervalSince(now) <= 30 * 60 }
}

/// One direction's plaintext transfer. Destination generation must match its last acknowledged baseline.
public struct ClipboardTransfer: Codable, Equatable, Sendable {
    public let scope: ClipboardScope
    public let sourceGeneration: UInt64
    public let destinationGeneration: UInt64
    public let text: String
    public init(scope: ClipboardScope, sourceGeneration: UInt64, destinationGeneration: UInt64, text: String) {
        self.scope = scope; self.sourceGeneration = sourceGeneration; self.destinationGeneration = destinationGeneration; self.text = text
    }
    public var validText: Bool { !text.isEmpty && text.utf8.count <= 4_096 }
}

/// Session state excludes clipboard content; only monotonic local generation and applied echo markers are retained.
public struct ClipboardSharingPolicy: Sendable {
    public enum Admission: Equatable, Sendable { case apply, conflict, reject }
    public private(set) var scope: ClipboardScope?
    public private(set) var localGeneration: UInt64 = 0
    private var acceptedRemote: UInt64 = 0
    private var suppressedLocal: UInt64?
    public init() {}
    public var enabled: Bool { scope != nil }
    /// Both real consents are explicit parameters. Baselines do not need or contain clipboard text.
    public mutating func activate(_ proposed: ClipboardScope, ownerAccepted: Bool, guestAccepted: Bool, baseline: UInt64, now: Date) -> Bool {
        guard scope == nil, ownerAccepted, guestAccepted, proposed.valid(at: now) else { return false }
        scope = proposed; localGeneration = baseline; acceptedRemote = 0; suppressedLocal = nil; return true
    }
    public mutating func revoke() { scope = nil; localGeneration = 0; acceptedRemote = 0; suppressedLocal = nil }
    public mutating func observeLocal(_ generation: UInt64, now: Date, peerReady: Bool = true) -> Bool {
        guard let scope, scope.valid(at: now), generation > localGeneration else { return false }
        localGeneration = generation
        if suppressedLocal == generation { suppressedLocal = nil; return false }
        return peerReady
    }
    public func admit(_ transfer: ClipboardTransfer, actualLocal: UInt64, now: Date) -> Admission {
        guard let scope, scope == transfer.scope, scope.valid(at: now), transfer.validText,
              transfer.sourceGeneration > acceptedRemote else { return .reject }
        guard transfer.destinationGeneration == actualLocal, actualLocal == localGeneration else { return .conflict }
        return .apply
    }
    /// Called only after an admitted exact transfer's write is verified; record no contents.
    public mutating func recordApplied(_ transfer: ClipboardTransfer, actualLocalBefore: UInt64, newLocal: UInt64, now: Date) -> Bool {
        guard admit(transfer, actualLocal: actualLocalBefore, now: now) == .apply, newLocal > actualLocalBefore else { return false }
        acceptedRemote = transfer.sourceGeneration; suppressedLocal = newLocal; return true
    }
}
