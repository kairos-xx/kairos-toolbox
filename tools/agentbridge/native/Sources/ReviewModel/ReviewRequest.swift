import Foundation

/// Where a displayed request came from.
///
/// There is deliberately no live case. Adding one requires an officially
/// supported channel and an independent security acceptance.
public enum ReviewProvenance: Equatable, Sendable {
    /// Built from local fixtures; no agent, mailbox or provider is involved.
    case synthetic
}

/// Whether a party's identity was established independently of its own claim.
public enum PartyIdentity: Equatable, Sendable {
    /// Identity established by the named evidence.
    case verified(evidence: String)
    /// Identity not established, with the reason shown to the reviewer.
    case unverified(reason: String)

    /// Whether the identity may support an authorization.
    public var isVerified: Bool {
        if case .verified = self { true } else { false }
    }
}

/// One side of the requested exchange.
public struct Party: Equatable, Sendable {
    /// Display name. Never treated as proof of identity.
    public var name: String
    /// Exact enrollment identifier, when one exists.
    public var identifier: String?
    /// Independent identity evidence.
    public var identity: PartyIdentity

    /// Creates a party for display.
    public init(name: String, identifier: String?, identity: PartyIdentity) {
        self.name = name
        self.identifier = identifier
        self.identity = identity
    }
}

/// What a single authorization would and would not cover.
public struct RequestedScope: Equatable, Sendable {
    /// The one thing being authorized.
    public var grants: String
    /// What stays outside the authorization.
    public var excludes: String

    /// Creates a scope description.
    public init(grants: String, excludes: String) {
        self.grants = grants
        self.excludes = excludes
    }
}

/// Proof that one exact recipient is reachable over a verified channel.
///
/// The initializer is package-scoped so that code outside this package cannot
/// present a channel as verified. Only synthetic fixtures create it today.
public struct VerifiedChannel: Equatable, Sendable {
    /// Exact enrollment the proof applies to.
    public let recipientIdentifier: String
    /// When the channel was verified.
    public let verifiedAt: Date

    package init(recipientIdentifier: String, verifiedAt: Date) {
        self.recipientIdentifier = recipientIdentifier
        self.verifiedAt = verifiedAt
    }
}

/// Connection state between AgentBridge and the recipient.
public enum ChannelStatus: Equatable, Sendable {
    /// No verified channel exists, with the reason shown to the reviewer.
    case unavailable(reason: String)
    /// Verification is still running.
    case checking
    /// The recipient's enrollment was revoked.
    case revoked
    /// A channel to one exact recipient is verified.
    case verified(VerifiedChannel)
}

/// Whether this Mac can ask its owner for Touch ID.
public enum TouchIDAvailability: Equatable, Sendable {
    /// Touch ID can be requested.
    case available
    /// Touch ID is missing, not set up or locked.
    case unavailable
}

/// Progress of the owner's decision, not of delivery.
public enum DecisionPhase: Equatable, Sendable {
    /// The owner has not decided.
    case pending
    /// The system Touch ID prompt is open.
    case awaitingTouchID
    /// The owner declined.
    case declined
    /// The owner authorized; delivery is reported separately.
    case authorized
}

/// Everything the owner sees before deciding about one exact message.
public struct ReviewRequest: Equatable, Sendable {
    /// Origin of the request.
    public let provenance: ReviewProvenance
    /// Stable request identifier.
    public let identifier: String
    /// Claimed sender and its evidence.
    public var sender: Party
    /// Exact recipient and its evidence.
    public var recipient: Party
    /// Requested scope, when supplied.
    public var scope: RequestedScope?
    /// Exact message text.
    public var message: String
    /// Deadline, when supplied.
    public var expiresAt: Date?
    /// Connection status.
    public var channel: ChannelStatus
    /// Touch ID availability.
    public var touchID: TouchIDAvailability
    /// Decision progress.
    public var phase: DecisionPhase

    /// Creates a request for display.
    public init(
        provenance: ReviewProvenance,
        identifier: String,
        sender: Party,
        recipient: Party,
        scope: RequestedScope?,
        message: String,
        expiresAt: Date?,
        channel: ChannelStatus,
        touchID: TouchIDAvailability,
        phase: DecisionPhase
    ) {
        self.provenance = provenance
        self.identifier = identifier
        self.sender = sender
        self.recipient = recipient
        self.scope = scope
        self.message = message
        self.expiresAt = expiresAt
        self.channel = channel
        self.touchID = touchID
        self.phase = phase
    }
}
