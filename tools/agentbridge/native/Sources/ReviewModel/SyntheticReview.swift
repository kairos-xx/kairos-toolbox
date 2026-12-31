import Foundation

/// Synthetic review states. No agent, mailbox or provider is involved.
public enum SyntheticReview: String, CaseIterable, Identifiable, Sendable {
    case noVerifiedChannel = "no-verified-channel"
    case checkingChannel = "checking-channel"
    case verifiedChannel = "verified-channel"
    case expiringSoon = "expiring-soon"
    case expired
    case channelRevoked = "channel-revoked"
    case senderUnverified = "sender-unverified"
    case detailsMissing = "details-missing"
    case touchIDUnavailable = "touch-id-unavailable"
    case hiddenCharacters = "hidden-characters"
    case awaitingTouchID = "awaiting-touch-id"
    case declined
    case authorized

    /// Fixed instant that every fixture is relative to: 31 December 2026, 15:00 UTC.
    public static let referenceDate = Date(timeIntervalSince1970: 1_798_729_200)

    public var id: String { rawValue }

    /// Name shown in the preview's state menu.
    public var title: String {
        switch self {
        case .noVerifiedChannel: "No verified channel"
        case .checkingChannel: "Checking channel"
        case .verifiedChannel: "Verified channel"
        case .expiringSoon: "Expiring soon"
        case .expired: "Expired"
        case .channelRevoked: "Recipient revoked"
        case .senderUnverified: "Sender not verified"
        case .detailsMissing: "Scope and expiry missing"
        case .touchIDUnavailable: "Touch ID unavailable"
        case .hiddenCharacters: "Hidden characters"
        case .awaitingTouchID: "Waiting for Touch ID"
        case .declined: "Declined"
        case .authorized: "Authorized"
        }
    }

    /// The request shown for this state, relative to `referenceDate`.
    public var request: ReviewRequest { request(relativeTo: Self.referenceDate) }

    /// The request shown for this state, relative to an explicit instant.
    public func request(relativeTo now: Date) -> ReviewRequest {
        var request = Self.verifiedRequest(at: now)
        switch self {
        case .verifiedChannel: break
        case .noVerifiedChannel: request = Self.currentMailboxRequest()
        case .checkingChannel: request.channel = .checking
        case .expiringSoon: request.expiresAt = now.addingTimeInterval(45)
        case .expired: request.expiresAt = now.addingTimeInterval(-60)
        case .channelRevoked: request.channel = .revoked
        case .senderUnverified: request.sender.identity = Self.unidentifiedSender
        case .detailsMissing:
            request.scope = nil
            request.expiresAt = nil
        case .touchIDUnavailable: request.touchID = .unavailable
        case .hiddenCharacters: request.message = Self.deceptiveMessage
        case .awaitingTouchID: request.phase = .awaitingTouchID
        case .declined: request.phase = .declined
        case .authorized: request.phase = .authorized
        }
        return request
    }

    private static let unidentifiedSender = PartyIdentity.unverified(
        reason: "The mailbox doesn’t record who submitted this."
    )

    private static let messageScope = RequestedScope(
        grants: "Send this message once",
        excludes: "Tools, files, commands and further messages aren’t included."
    )

    private static let deceptiveMessage = """
        Please approve the report in invoice\u{202E}fdp.exe\u{202C} today.
        The account is pay\u{200B}ments-test.
        """

    private static func verifiedRequest(at now: Date) -> ReviewRequest {
        let recipient = "synthetic-recipient-7f3a91c2"
        return ReviewRequest(
            provenance: .synthetic,
            identifier: "synthetic-request-001",
            sender: Party(
                name: "Claude Code",
                identifier: "synthetic-sender-20b4de85",
                identity: .verified(evidence: "Verified by owner enrollment")
            ),
            recipient: Party(
                name: "Codex",
                identifier: recipient,
                identity: .verified(evidence: "Verified by owner enrollment")
            ),
            scope: messageScope,
            message: """
                Synthetic test message.

                Please report the current validation result and any blockers only.
                Leave out private data and credentials.
                """,
            expiresAt: now.addingTimeInterval(540),
            channel: .verified(
                VerifiedChannel(recipientIdentifier: recipient, verifiedAt: now.addingTimeInterval(-30))
            ),
            touchID: .available,
            phase: .pending
        )
    }

    /// What today's mailbox could actually supply for a message to a dot.
    private static func currentMailboxRequest() -> ReviewRequest {
        ReviewRequest(
            provenance: .synthetic,
            identifier: "synthetic-request-002",
            sender: Party(name: "Claude Code", identifier: nil, identity: unidentifiedSender),
            recipient: Party(
                name: "Dot",
                identifier: nil,
                identity: .unverified(reason: "No enrollment exists for this recipient.")
            ),
            scope: messageScope,
            message: """
                Synthetic test message.

                Please confirm that you received this and reply with the word “received”.
                """,
            expiresAt: nil,
            channel: .unavailable(
                reason: "AgentBridge has no confirmed route to this recipient. Installing the skill doesn’t create one."
            ),
            touchID: .available,
            phase: .pending
        )
    }
}
