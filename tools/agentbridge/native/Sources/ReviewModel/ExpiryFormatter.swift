import Foundation

/// How soon the request stops being valid.
public enum ExpiryUrgency: Equatable, Sendable {
    /// No deadline was supplied.
    case missing
    /// More than one minute remains.
    case active
    /// One minute or less remains.
    case soon
    /// The deadline has passed.
    case expired
}

/// Reviewer-facing expiry copy.
public struct ExpiryDescription: Equatable, Sendable {
    /// Urgency, used for the icon and for announcements.
    public let urgency: ExpiryUrgency
    /// Absolute local deadline.
    public let absolute: String
    /// Remaining time, when a deadline exists.
    public let relative: String?
}

/// Formats a deadline against an explicit instant.
public struct ExpiryFormatter: Sendable {
    private let locale: Locale
    private let timeZone: TimeZone

    /// Creates a formatter for the reviewer's locale and time zone.
    public init(locale: Locale = .current, timeZone: TimeZone = .current) {
        self.locale = locale
        self.timeZone = timeZone
    }

    /// Describes a deadline at one instant.
    public func describe(expiresAt: Date?, at now: Date) -> ExpiryDescription {
        guard let expiresAt else {
            return ExpiryDescription(urgency: .missing, absolute: "Not supplied", relative: nil)
        }
        let remaining = expiresAt.timeIntervalSince(now)
        return ExpiryDescription(
            urgency: remaining <= 0 ? .expired : remaining <= 60 ? .soon : .active,
            absolute: moment(expiresAt),
            relative: remaining <= 0 ? "Expired" : "\(Self.duration(remaining)) left"
        )
    }

    /// Formats one instant for the reviewer's locale and time zone.
    public func moment(_ date: Date) -> String {
        let formatter = DateFormatter()
        formatter.locale = locale
        formatter.timeZone = timeZone
        formatter.dateStyle = .medium
        formatter.timeStyle = .short
        return formatter.string(from: date)
    }

    /// Rounds up so that a live request never reads as zero.
    private static func duration(_ interval: TimeInterval) -> String {
        guard interval >= 60 else { return "\(Int(interval.rounded(.up))) sec" }
        let minutes = Int((interval / 60).rounded(.up))
        guard minutes >= 60 else { return "\(minutes) min" }
        return minutes % 60 == 0 ? "\(minutes / 60) hr" : "\(minutes / 60) hr \(minutes % 60) min"
    }
}
