import Foundation

/// One reason why authorization is off, in the order shown to the reviewer.
public enum AuthorizationBlocker: CaseIterable, Equatable, Sendable {
    case alreadyDecided
    case awaitingTouchID
    case expired
    case channelUnavailable
    case channelChecking
    case channelRevoked
    case channelRecipientMismatch
    case senderUnverified
    case recipientUnverified
    case scopeMissing
    case expiryMissing
    case messageInvalid
    case touchIDUnavailable

    /// Reviewer-facing explanation, written as one complete sentence.
    public var explanation: String {
        switch self {
        case .alreadyDecided: "You already decided on this request."
        case .awaitingTouchID: "Use Touch ID to finish, or cancel in the system prompt."
        case .expired: "This request expired. The sender has to ask again."
        case .channelUnavailable: "You can’t authorize this because there’s no verified channel."
        case .channelChecking: "You can authorize this once the channel is verified."
        case .channelRevoked: "You can’t authorize this because the recipient was revoked."
        case .channelRecipientMismatch: "You can’t authorize this because the channel belongs to another recipient."
        case .senderUnverified: "You can’t authorize this because the sender isn’t verified."
        case .recipientUnverified: "You can’t authorize this because the recipient isn’t verified."
        case .scopeMissing: "You can’t authorize this because the scope wasn’t supplied."
        case .expiryMissing: "You can’t authorize this because it has no expiry."
        case .messageInvalid: "You can’t authorize this because the message is empty or over 16 KB."
        case .touchIDUnavailable: "You can’t authorize this because Touch ID isn’t available on this Mac."
        }
    }
}

/// Which decisions the reviewer can take right now.
public struct ReviewAvailability: Equatable, Sendable {
    /// Whether the request can be declined.
    public let canDecline: Bool
    /// Every reason why authorization is off.
    public let blockers: [AuthorizationBlocker]

    /// Authorization needs every check to pass.
    public var canAuthorize: Bool { blockers.isEmpty }
}

/// Fail-closed rules for the two decisions.
public enum ReviewPolicy {
    /// Mailbox limit for one message, in UTF-8 bytes (`Limits.payload_bytes`).
    public static let messageBudget = 16_384

    /// Evaluates both decisions at one instant.
    ///
    /// Declining only records a local refusal, so it needs no channel.
    public static func evaluate(_ request: ReviewRequest, at now: Date) -> ReviewAvailability {
        if let settled = settledBlocker(request, at: now) {
            return ReviewAvailability(canDecline: false, blockers: [settled])
        }
        let blockers = [
            channelBlocker(request),
            request.sender.identity.isVerified ? nil : .senderUnverified,
            request.recipient.identity.isVerified ? nil : .recipientUnverified,
            request.scope == nil ? .scopeMissing : nil,
            request.expiresAt == nil ? .expiryMissing : nil,
            isSendable(request.message) ? nil : .messageInvalid,
            request.touchID == .available ? nil : .touchIDUnavailable
        ].compactMap(\.self)
        return ReviewAvailability(canDecline: true, blockers: blockers)
    }

    private static func settledBlocker(_ request: ReviewRequest, at now: Date) -> AuthorizationBlocker? {
        switch request.phase {
        case .declined, .authorized: .alreadyDecided
        case .awaitingTouchID: .awaitingTouchID
        case .pending: request.expiresAt.map { $0 <= now } == true ? .expired : nil
        }
    }

    private static func channelBlocker(_ request: ReviewRequest) -> AuthorizationBlocker? {
        switch request.channel {
        case .unavailable: .channelUnavailable
        case .checking: .channelChecking
        case .revoked: .channelRevoked
        case .verified(let channel):
            channel.recipientIdentifier == request.recipient.identifier ? nil : .channelRecipientMismatch
        }
    }

    private static func isSendable(_ message: String) -> Bool {
        message.utf8.count <= messageBudget
            && !message.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }
}
