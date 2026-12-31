import AppKit
import XCTest
@testable import ReviewInterface
@testable import ReviewModel

/// Pointer, keyboard and focus behavior of the two decisions.
@MainActor
final class ReviewControlTests: XCTestCase {
    override class func setUp() {
        super.setUp()
        MainActor.assumeIsolated { _ = NSApplication.shared }
    }

    func testControlsFollowThePolicyInEveryState() {
        for state in SyntheticReview.allCases {
            let harness = ReviewHarness(state)
            defer { harness.close() }
            let availability = ReviewPolicy.evaluate(state.request, at: harness.now)
            XCTAssertEqual(harness.controller.declineButton.isEnabled, availability.canDecline, state.rawValue)
            XCTAssertEqual(harness.controller.authorizeButton.isEnabled, availability.canAuthorize, state.rawValue)
            harness.controller.authorizeButton.performClick(nil)
            harness.controller.declineButton.performClick(nil)
            XCTAssertEqual(
                harness.decisions.map(\.action),
                (availability.canAuthorize ? [.authorizeWithTouchID] : []) + (availability.canDecline ? [.decline] : []),
                state.rawValue
            )
        }
    }

    func testDecisionCarriesTheExactRequestOnScreen() {
        let harness = ReviewHarness(.verifiedChannel)
        defer { harness.close() }
        harness.controller.authorizeButton.performClick(nil)
        XCTAssertEqual(harness.decisions, [
            ReviewDecision(action: .authorizeWithTouchID, request: SyntheticReview.verifiedChannel.request)
        ])
    }

    func testReturnAloneNeverAuthorizes() throws {
        let harness = ReviewHarness(.verifiedChannel)
        defer { harness.close() }
        try harness.press("\r", code: 36)
        try harness.press(" ", code: 49)
        XCTAssertEqual(harness.decisions, [])
        try harness.press("\r", code: 36, modifiers: .command)
        XCTAssertEqual(harness.decisions.map(\.action), [.authorizeWithTouchID])
    }

    func testCommandReturnDoesNothingWithoutAVerifiedChannel() throws {
        let harness = ReviewHarness(.noVerifiedChannel)
        defer { harness.close() }
        try harness.press("\r", code: 36, modifiers: .command)
        XCTAssertEqual(harness.decisions, [])
    }

    func testEscapeDeclines() throws {
        let harness = ReviewHarness(.noVerifiedChannel)
        defer { harness.close() }
        try harness.press("\u{1B}", code: 53)
        XCTAssertEqual(harness.decisions.map(\.action), [.decline])
    }

    func testTabVisitsMessageDeclineAuthorizeAndReturns() throws {
        let harness = ReviewHarness(.verifiedChannel)
        defer { harness.close() }
        let controller = harness.controller
        XCTAssertIdentical(harness.window.firstResponder, controller.messageView.textView)
        try harness.press("\t", code: 48)
        XCTAssertIdentical(harness.window.firstResponder, controller.declineButton)
        harness.window.selectNextKeyView(nil)
        XCTAssertIdentical(harness.window.firstResponder, controller.authorizeButton)
        harness.window.selectNextKeyView(nil)
        XCTAssertIdentical(harness.window.firstResponder, controller.messageView.textView)
        try harness.press("\u{19}", code: 48, modifiers: .shift)
        XCTAssertIdentical(harness.window.firstResponder, controller.authorizeButton)
    }

    func testSpaceActivatesTheFocusedDecisionOnly() throws {
        let harness = ReviewHarness(.verifiedChannel)
        defer { harness.close() }
        XCTAssertTrue(harness.window.makeFirstResponder(harness.controller.authorizeButton))
        try harness.press(" ", code: 49)
        XCTAssertEqual(harness.decisions.map(\.action), [.authorizeWithTouchID])
    }

    func testTabSkipsAuthorizeWhenItIsOff() throws {
        let harness = ReviewHarness(.noVerifiedChannel)
        defer { harness.close() }
        try harness.press("\t", code: 48)
        XCTAssertIdentical(harness.window.firstResponder, harness.controller.declineButton)
        harness.window.selectNextKeyView(nil)
        XCTAssertIdentical(harness.window.firstResponder, harness.controller.messageView.textView)
    }

    func testMessageShowsWhenItHasFocus() {
        let harness = ReviewHarness(.verifiedChannel)
        defer { harness.close() }
        XCTAssertEqual(harness.controller.messageView.borderWidth, 2)
        harness.window.makeFirstResponder(harness.controller.declineButton)
        XCTAssertEqual(harness.controller.messageView.borderWidth, 1)
    }

    func testExpiryBetweenRefreshesStillBlocksTheClick() {
        let harness = ReviewHarness(.expiringSoon)
        defer { harness.close() }
        harness.now += 45
        XCTAssertTrue(harness.controller.authorizeButton.isEnabled, "Precondition: the control is stale")
        harness.controller.authorizeButton.performClick(nil)
        XCTAssertEqual(harness.decisions, [])
        XCTAssertFalse(harness.controller.authorizeButton.isEnabled)
    }

    func testExpiryIsAnnouncedOnceAndMovesFocusToSafety() {
        let harness = ReviewHarness(.expiringSoon)
        defer { harness.close() }
        harness.window.makeFirstResponder(harness.controller.authorizeButton)
        XCTAssertIdentical(harness.window.firstResponder, harness.controller.authorizeButton)
        harness.now += 20
        harness.controller.refresh()
        XCTAssertEqual(harness.announcements, [], "The countdown itself must stay quiet")
        harness.now += 25
        harness.controller.refresh()
        harness.controller.refresh()
        XCTAssertEqual(harness.announcements, [AuthorizationBlocker.expired.explanation])
        XCTAssertIdentical(harness.window.firstResponder, harness.controller.messageView.textView)
    }

    func testClosingStopsTheTimerAndReleasesTheReview() {
        weak var released: ReviewViewController?
        autoreleasepool {
            let harness = ReviewHarness(.verifiedChannel)
            released = harness.controller
            harness.close()
            harness.window.contentView = nil
        }
        XCTAssertNil(released)
    }
}
