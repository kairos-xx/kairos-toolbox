import Foundation
import XCTest
@testable import ReviewModel

/// Expiry copy is derived from an injected clock, never the wall clock.
final class ExpiryDescriptionTests: XCTestCase {
    private let now = SyntheticReview.referenceDate
    private let formatter = ExpiryFormatter(
        locale: Locale(identifier: "en_GB"),
        timeZone: TimeZone(identifier: "UTC") ?? .gmt
    )

    private func describe(_ seconds: TimeInterval?) -> ExpiryDescription {
        formatter.describe(expiresAt: seconds.map(now.addingTimeInterval), at: now)
    }

    func testMissingExpiryIsStated() {
        XCTAssertEqual(describe(nil), ExpiryDescription(urgency: .missing, absolute: "Not supplied", relative: nil))
    }

    func testRemainingTimeIsRoundedUpAndNeverShowsZero() {
        XCTAssertEqual(describe(540).relative, "9 min left")
        XCTAssertEqual(describe(539.2).relative, "9 min left")
        XCTAssertEqual(describe(60).relative, "1 min left")
        XCTAssertEqual(describe(59).relative, "59 sec left")
        XCTAssertEqual(describe(0.2).relative, "1 sec left")
        XCTAssertEqual(describe(7_260).relative, "2 hr 1 min left")
    }

    func testUrgencyChangesAtOneMinuteAndAtExpiry() {
        XCTAssertEqual(describe(61).urgency, .active)
        XCTAssertEqual(describe(60).urgency, .soon)
        XCTAssertEqual(describe(0).urgency, .expired)
        XCTAssertEqual(describe(-1).relative, "Expired")
    }

    func testAbsoluteTimeUsesTheReviewersLocale() {
        XCTAssertEqual(describe(540).absolute, "31 Dec 2026 at 15:09")
    }
}
