import Foundation

/// Pending enrollment contains no active credential or command authority.
public struct GuestEnrollmentOffer: Codable, Equatable, Sendable {
    public let session: UUID
    public let instance: UUID
    public let nonce: UUID
    public static let preparationSeconds: TimeInterval = 15 * 60
    public static let reviewSeconds: TimeInterval = 5 * 60
    public let expiry: Date
    public let reviewAllowance: TimeInterval
    public init(session: UUID, instance: UUID, nonce: UUID = UUID(), expiry: Date, reviewAllowance: TimeInterval = GuestEnrollmentOffer.reviewSeconds) {
        self.session = session; self.instance = instance; self.nonce = nonce; self.expiry = expiry; self.reviewAllowance = reviewAllowance
    }
    public var hardExpiry: Date { expiry.addingTimeInterval(reviewAllowance) }
    public func valid(at now: Date) -> Bool { expiry > now && expiry.timeIntervalSince(now) <= Self.preparationSeconds && reviewAllowance > 0 && reviewAllowance <= Self.reviewSeconds }
}

/// Cooperative guest-local receipt, scoped to the exact offer and locally approved capabilities.
public struct GuestEnrollmentAcceptance: Codable, Equatable, Sendable {
    public let offer: GuestEnrollmentOffer
    public let execution: Bool
    public let workspace: String?
    public let executables: [String]
    public let exchange: String?
    public let allowPull: Bool
    public let allowLogs: Bool
    public let sshUser: String?
    public let allowVerifiedShutdown: Bool?
    public init(offer: GuestEnrollmentOffer, execution: Bool, workspace: String? = nil, executables: [String] = [], exchange: String? = nil, allowPull: Bool = false, allowLogs: Bool = false, sshUser: String? = nil, allowVerifiedShutdown: Bool? = nil) {
        self.offer = offer; self.execution = execution; self.workspace = workspace; self.executables = executables; self.exchange = exchange; self.allowPull = allowPull; self.allowLogs = allowLogs; self.sshUser = sshUser; self.allowVerifiedShutdown = allowVerifiedShutdown
    }
    public func valid(for expected: GuestEnrollmentOffer, at now: Date) -> Bool {
        guard offer == expected, offer.valid(at: now), executables.count <= 16, executables.allSatisfy({ $0.hasPrefix("/") && $0.utf8.count <= 512 }),
              [workspace, exchange, sshUser].compactMap({ $0 }).allSatisfy({ $0.utf8.count <= 512 }) else { return false }
        return execution ? workspace?.hasPrefix("/") == true && !executables.isEmpty : workspace == nil && executables.isEmpty && exchange == nil && !allowPull && !allowLogs && sshUser == nil && allowVerifiedShutdown != true
    }
    public var review: String {
        guard execution else { return "Guest display, input and clipboard only. No shell, file transfer, logs or SSH disclosure." }
        return "Guest workspace: \(workspace ?? "none")\nApproved executables: \(executables.joined(separator: ", "))\nExchange: \(exchange ?? "none") · export: \(allowPull ? "yes" : "no") · logs: \(allowLogs ? "yes" : "no") · SSH endpoint: \(sshUser ?? "none")\nFixed verified-base guest shutdown: \(allowVerifiedShutdown == true ? "enabled after separate owner confirmation" : "disabled")"
    }
}

/// Non-authoritative, immutable acknowledgement of the exact first observed guest receipt.
public struct GuestEnrollmentReview: Codable, Equatable, Sendable {
    public let acceptance: GuestEnrollmentAcceptance
    public let nonce: UUID
    public let observedAt: Date
    public let expiry: Date
    public init?(acceptance: GuestEnrollmentAcceptance, offer: GuestEnrollmentOffer, observedAt: Date, nonce: UUID = UUID()) {
        guard acceptance.valid(for: offer, at: observedAt) else { return nil }
        self.acceptance = acceptance; self.nonce = nonce; self.observedAt = observedAt
        expiry = min(offer.hardExpiry, observedAt.addingTimeInterval(offer.reviewAllowance))
    }
    public func matches(_ expected: GuestEnrollmentAcceptance) -> Bool {
        guard acceptance == expected, acceptance.valid(for: expected.offer, at: observedAt) else { return false }
        return expiry == min(expected.offer.hardExpiry, observedAt.addingTimeInterval(expected.offer.reviewAllowance))
    }
    public func valid(for expected: GuestEnrollmentAcceptance, at now: Date) -> Bool {
        matches(expected) && now >= observedAt && now < expiry
    }
}

/// Host-only clock/frozen receipt state. Repeated observations never extend either phase.
public struct GuestEnrollmentTimeline: Sendable {
    public let offer: GuestEnrollmentOffer
    private let preparationEnd: TimeInterval
    private let hardEnd: TimeInterval
    private var reviewEnd: TimeInterval?
    public private(set) var review: GuestEnrollmentReview?
    private var revoked = false
    private var activated = false
    public init?(offer: GuestEnrollmentOffer, now: Date, uptime: TimeInterval) {
        guard offer.valid(at: now), uptime.isFinite, uptime >= 0 else { return nil }
        self.offer = offer; preparationEnd = uptime + offer.expiry.timeIntervalSince(now)
        hardEnd = preparationEnd + offer.reviewAllowance
    }
    public func live(now: Date, uptime: TimeInterval) -> Bool {
        guard !revoked, !activated, uptime.isFinite else { return false }
        if let review, let reviewEnd { return review.valid(for: review.acceptance, at: now) && uptime < reviewEnd }
        return offer.valid(at: now) && uptime < preparationEnd
    }
    public mutating func observe(_ acceptance: GuestEnrollmentAcceptance, now: Date, uptime: TimeInterval) -> GuestEnrollmentReview? {
        guard live(now: now, uptime: uptime) else { return nil }
        if let review { return review.acceptance == acceptance ? review : nil }
        guard let frozen = GuestEnrollmentReview(acceptance: acceptance, offer: offer, observedAt: now) else { return nil }
        review = frozen; reviewEnd = min(hardEnd, uptime + offer.reviewAllowance)
        return frozen
    }
    public mutating func activate(acceptance: GuestEnrollmentAcceptance, currentInstance: UUID, ownerConfirmed: Bool, consoleReleased: Bool, now: Date, uptime: TimeInterval) -> GuestEnrollmentActivation? {
        guard live(now: now, uptime: uptime), let review, review.acceptance == acceptance,
              ownerConfirmed, consoleReleased, currentInstance == offer.instance,
              let activation = GuestEnrollmentActivation(review: review, activatedAt: now) else { return nil }
        activated = true; return activation
    }
    public mutating func revoke() { revoked = true }
}

/// Fresh, exact activation issued only after both affirmative decisions; not a reusable guest receipt.
public struct GuestEnrollmentActivation: Codable, Equatable, Sendable {
    public let review: GuestEnrollmentReview
    public let nonce: UUID
    public let activatedAt: Date
    public let expiry: Date
    public init?(review: GuestEnrollmentReview, activatedAt: Date, nonce: UUID = UUID()) {
        guard review.valid(for: review.acceptance, at: activatedAt) else { return nil }
        self.review = review; self.nonce = nonce; self.activatedAt = activatedAt; expiry = activatedAt.addingTimeInterval(30 * 60)
    }
    public func matches(_ expected: GuestEnrollmentReview, lease: Lease) -> Bool {
        review == expected && review.valid(for: expected.acceptance, at: activatedAt) && expiry == activatedAt.addingTimeInterval(30 * 60) && lease.session == review.acceptance.offer.session && lease.expiry == expiry
    }
}

/// Guest helper acknowledges the actual fresh activation, before a host connection is published.
public struct GuestEnrollmentReady: Codable, Equatable, Sendable {
    public let session: UUID
    public let instance: UUID
    public let offerNonce: UUID
    public let reviewNonce: UUID
    public let activationNonce: UUID
    public init(activation: GuestEnrollmentActivation) {
        let offer = activation.review.acceptance.offer
        session = offer.session; instance = offer.instance; offerNonce = offer.nonce; reviewNonce = activation.review.nonce; activationNonce = activation.nonce
    }
    public func matches(_ activation: GuestEnrollmentActivation) -> Bool { self == GuestEnrollmentReady(activation: activation) }
}

/// Temporary owner-input fence for the exact existing guest lease; no new authority.
public struct GuestConsoleFence: Codable, Equatable, Sendable {
    public let session: UUID
    public let instance: UUID
    public let nonce: UUID
    public init(session: UUID, instance: UUID, nonce: UUID = UUID()) { self.session = session; self.instance = instance; self.nonce = nonce }
}

/// One-shot finalizer for the exact sealed guest shutdown; no commands or paths are supplied by the caller.
public struct VerifiedShutdownIntent: Codable, Equatable, Sendable {
    public let session: UUID
    public let instance: UUID
    public let command: UUID
    public let nonce: UUID
    public let parentPID: Int32
    public let expiry: Date
    public init(session: UUID, instance: UUID, command: UUID, nonce: UUID = UUID(), parentPID: Int32, expiry: Date) {
        self.session = session; self.instance = instance; self.command = command; self.nonce = nonce; self.parentPID = parentPID; self.expiry = expiry
    }
    public func valid(session: UUID, instance: UUID, command: UUID, now: Date) -> Bool {
        self.session == session && self.instance == instance && self.command == command && parentPID > 1 && expiry > now && expiry.timeIntervalSince(now) <= 15
    }
}

