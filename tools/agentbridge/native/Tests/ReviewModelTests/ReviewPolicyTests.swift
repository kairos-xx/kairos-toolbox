import Foundation
import XCTest
@testable import ReviewModel

/// Authorization must fail closed; declining must stay available while pending.
final class ReviewPolicyTests: XCTestCase {
    private let now = SyntheticReview.referenceDate

    private func evaluate(_ review: SyntheticReview) -> ReviewAvailability {
        ReviewPolicy.evaluate(review.request, at: now)
    }

    func testOnlyFullyVerifiedPendingStatesCanBeAuthorized() {
        let authorizable = SyntheticReview.allCases.filter { evaluate($0).canAuthorize }
        XCTAssertEqual(authorizable, [.verifiedChannel, .expiringSoon, .hiddenCharacters])
    }

    func testNoVerifiedChannelBlocksAuthorizeButNotDecline() {
        let availability = evaluate(.noVerifiedChannel)
        XCTAssertFalse(availability.canAuthorize)
        XCTAssertTrue(availability.canDecline)
        XCTAssertEqual(availability.blockers.first, .channelUnavailable)
    }

    func testCurrentMailboxGapsAreEachReported() {
        let blockers = evaluate(.noVerifiedChannel).blockers
        XCTAssertTrue(blockers.contains(.senderUnverified))
        XCTAssertTrue(blockers.contains(.expiryMissing))
    }

    func testEveryPartialVerificationStillBlocks() {
        XCTAssertEqual(evaluate(.checkingChannel).blockers, [.channelChecking])
        XCTAssertEqual(evaluate(.channelRevoked).blockers, [.channelRevoked])
        XCTAssertEqual(evaluate(.senderUnverified).blockers, [.senderUnverified])
        XCTAssertEqual(evaluate(.detailsMissing).blockers, [.scopeMissing, .expiryMissing])
        XCTAssertEqual(evaluate(.touchIDUnavailable).blockers, [.touchIDUnavailable])
    }

    func testChannelVerifiedForAnotherRecipientIsRejected() {
        var request = SyntheticReview.verifiedChannel.request
        request.channel = .verified(
            VerifiedChannel(recipientIdentifier: "another-recipient", verifiedAt: now)
        )
        let availability = ReviewPolicy.evaluate(request, at: now)
        XCTAssertFalse(availability.canAuthorize)
        XCTAssertEqual(availability.blockers, [.channelRecipientMismatch])
    }

    func testExpiryBoundaryMatchesTheMailboxRule() throws {
        let request = SyntheticReview.verifiedChannel.request
        let expiry = try XCTUnwrap(request.expiresAt)
        let before = expiry.addingTimeInterval(-0.001)
        XCTAssertTrue(ReviewPolicy.evaluate(request, at: before).canAuthorize)
        XCTAssertEqual(ReviewPolicy.evaluate(request, at: expiry).blockers, [.expired])
        XCTAssertFalse(ReviewPolicy.evaluate(request, at: expiry).canDecline)
    }

    func testSettledAndInFlightRequestsAcceptNoDecision() {
        for review in [SyntheticReview.awaitingTouchID, .declined, .authorized, .expired] {
            let availability = evaluate(review)
            XCTAssertFalse(availability.canAuthorize, review.rawValue)
            XCTAssertFalse(availability.canDecline, review.rawValue)
        }
    }

    func testMessageBudgetMatchesTheMailbox() {
        var request = SyntheticReview.verifiedChannel.request
        request.message = String(repeating: "é", count: 8_192)
        XCTAssertTrue(ReviewPolicy.evaluate(request, at: now).canAuthorize)
        request.message += "a"
        XCTAssertEqual(ReviewPolicy.evaluate(request, at: now).blockers, [.messageInvalid])
        request.message = " \n\t"
        XCTAssertEqual(ReviewPolicy.evaluate(request, at: now).blockers, [.messageInvalid])
    }

    func testEveryBlockerExplainsItself() {
        for blocker in AuthorizationBlocker.allCases {
            XCTAssertFalse(blocker.explanation.isEmpty)
            XCTAssertTrue(blocker.explanation.hasSuffix("."), blocker.explanation)
        }
    }
}
