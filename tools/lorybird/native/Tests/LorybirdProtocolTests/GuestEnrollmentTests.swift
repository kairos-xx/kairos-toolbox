import XCTest
@testable import LorybirdProtocol

final class GuestEnrollmentTests: XCTestCase {
    func testLateAcceptanceGetsFixedReviewWindowAndExactDualConsent() throws {
        let now = Date(), instance = UUID(), uptime: TimeInterval = 100
        let offer = GuestEnrollmentOffer(session: UUID(), instance: instance, expiry: now.addingTimeInterval(60))
        var timeline = try XCTUnwrap(GuestEnrollmentTimeline(offer: offer, now: now, uptime: uptime))
        let receipt = GuestEnrollmentAcceptance(offer: offer, execution: false)
        XCTAssertNil(timeline.activate(acceptance: receipt, currentInstance: instance, ownerConfirmed: true, consoleReleased: true, now: now, uptime: uptime))
        let observedAt = offer.expiry.addingTimeInterval(-0.001), observedUptime = uptime + 59.999
        let review = try XCTUnwrap(timeline.observe(receipt, now: observedAt, uptime: observedUptime))
        XCTAssertEqual(review.expiry.timeIntervalSince(observedAt), GuestEnrollmentOffer.reviewSeconds, accuracy: 0.0001)
        let afterPreparation = offer.expiry.addingTimeInterval(1), afterPreparationUptime = uptime + 61
        XCTAssertTrue(timeline.live(now: afterPreparation, uptime: afterPreparationUptime))
        XCTAssertEqual(timeline.observe(receipt, now: afterPreparation, uptime: afterPreparationUptime), review)
        XCTAssertNil(timeline.activate(acceptance: receipt, currentInstance: instance, ownerConfirmed: false, consoleReleased: true, now: afterPreparation, uptime: afterPreparationUptime))
        XCTAssertNil(timeline.activate(acceptance: receipt, currentInstance: instance, ownerConfirmed: true, consoleReleased: false, now: afterPreparation, uptime: afterPreparationUptime))
        XCTAssertNil(timeline.activate(acceptance: receipt, currentInstance: UUID(), ownerConfirmed: true, consoleReleased: true, now: afterPreparation, uptime: afterPreparationUptime))
        let activation = try XCTUnwrap(timeline.activate(acceptance: receipt, currentInstance: instance, ownerConfirmed: true, consoleReleased: true, now: afterPreparation, uptime: afterPreparationUptime))
        XCTAssertEqual(activation.expiry.timeIntervalSince(afterPreparation), 1800, accuracy: 0.0001)
        XCTAssertFalse(timeline.live(now: afterPreparation, uptime: afterPreparationUptime))
        XCTAssertNil(timeline.activate(acceptance: receipt, currentInstance: instance, ownerConfirmed: true, consoleReleased: true, now: afterPreparation, uptime: afterPreparationUptime))
        let lease = Lease(session: offer.session, expiry: activation.expiry)
        XCTAssertTrue(activation.matches(review, lease: lease))
        XCTAssertFalse(activation.matches(review, lease: Lease(session: offer.session, expiry: activation.expiry.addingTimeInterval(1))))
        XCTAssertTrue(GuestEnrollmentReady(activation: activation).matches(activation))
        let otherActivation = try XCTUnwrap(GuestEnrollmentActivation(review: review, activatedAt: afterPreparation))
        XCTAssertFalse(GuestEnrollmentReady(activation: otherActivation).matches(activation))
    }
    func testPreparationAndReviewDeadlinesCannotRenewOrReplay() throws {
        let now = Date(), instance = UUID(), uptime: TimeInterval = 100
        let offer = GuestEnrollmentOffer(session: UUID(), instance: instance, expiry: now.addingTimeInterval(60))
        let receipt = GuestEnrollmentAcceptance(offer: offer, execution: false)
        var late = try XCTUnwrap(GuestEnrollmentTimeline(offer: offer, now: now, uptime: uptime))
        XCTAssertNil(late.observe(receipt, now: offer.expiry, uptime: 160))
        XCTAssertNil(late.observe(receipt, now: offer.expiry.addingTimeInterval(1), uptime: 161))
        // A wall-clock rollback cannot extend host monotonic preparation.
        XCTAssertNil(late.observe(receipt, now: now.addingTimeInterval(1), uptime: 161))
        var timeline = try XCTUnwrap(GuestEnrollmentTimeline(offer: offer, now: now, uptime: uptime))
        let review = try XCTUnwrap(timeline.observe(receipt, now: now, uptime: uptime))
        let changed = GuestEnrollmentAcceptance(offer: offer, execution: true, workspace: "/guest", executables: ["/usr/bin/tool"])
        XCTAssertNil(timeline.observe(changed, now: now.addingTimeInterval(1), uptime: 101))
        XCTAssertNil(timeline.activate(acceptance: changed, currentInstance: instance, ownerConfirmed: true, consoleReleased: true, now: now.addingTimeInterval(1), uptime: 101))
        XCTAssertNil(timeline.activate(acceptance: receipt, currentInstance: instance, ownerConfirmed: true, consoleReleased: true, now: review.expiry, uptime: 400))
        XCTAssertNil(timeline.observe(receipt, now: now.addingTimeInterval(1), uptime: 400))
        var revoked = try XCTUnwrap(GuestEnrollmentTimeline(offer: offer, now: now, uptime: uptime))
        _ = revoked.observe(receipt, now: now, uptime: uptime); revoked.revoke()
        XCTAssertNil(revoked.observe(receipt, now: now.addingTimeInterval(1), uptime: 101))
        XCTAssertNil(revoked.activate(acceptance: receipt, currentInstance: instance, ownerConfirmed: true, consoleReleased: true, now: now.addingTimeInterval(1), uptime: 101))
    }
    func testScopeAndNonceValidation() throws {
        let now = Date(), instance = UUID(), offer = GuestEnrollmentOffer(session: UUID(), instance: instance, expiry: now.addingTimeInterval(60))
        XCTAssertFalse(GuestEnrollmentAcceptance(offer: offer, execution: false, workspace: "/tmp").valid(for: offer, at: now))
        XCTAssertFalse(GuestEnrollmentAcceptance(offer: offer, execution: true, workspace: "/tmp", executables: ["relative"]).valid(for: offer, at: now))
        XCTAssertTrue(GuestEnrollmentAcceptance(offer: offer, execution: true, workspace: "/tmp", executables: ["/usr/bin/true"]).valid(for: offer, at: now))
        let wrong = GuestEnrollmentOffer(session: offer.session, instance: instance, expiry: offer.expiry)
        XCTAssertFalse(GuestEnrollmentAcceptance(offer: wrong, execution: false).valid(for: offer, at: now))
        let receipt = GuestEnrollmentAcceptance(offer: offer, execution: false)
        let review = try XCTUnwrap(GuestEnrollmentReview(acceptance: receipt, offer: offer, observedAt: now))
        XCTAssertFalse(review.matches(GuestEnrollmentAcceptance(offer: wrong, execution: false)))
        XCTAssertNil(GuestEnrollmentReview(acceptance: receipt, offer: offer, observedAt: offer.expiry))
        let overlong = GuestEnrollmentOffer(session: UUID(), instance: instance, expiry: now.addingTimeInterval(60), reviewAllowance: 301)
        XCTAssertFalse(overlong.valid(at: now))
    }
}
