import XCTest
@testable import ReviewModel

/// The reviewer must see every character that would be sent.
final class MessageInspectionTests: XCTestCase {
    func testOrdinaryTextIsShownUnchanged() {
        let message = "Olá, João.\n\tPrimeira linha\nשלום 👩‍👩‍👧 ❤️ 👍🏽"
        let inspection = MessageInspection(message)
        XCTAssertEqual(inspection.display, message)
        XCTAssertEqual(inspection.hiddenCount, 0)
        XCTAssertEqual(inspection.lines, 3)
        XCTAssertEqual(inspection.bytes, message.utf8.count)
    }

    func testBidirectionalAndZeroWidthCharactersBecomeVisible() {
        let inspection = MessageInspection("safe\u{202E}txt\u{200B}\u{2066}")
        XCTAssertEqual(inspection.hiddenCount, 3)
        XCTAssertEqual(inspection.display, "safe⟦U+202E⟧txt⟦U+200B⟧⟦U+2066⟧")
        XCTAssertEqual(inspection.segments.filter(\.isHidden).count, 3)
    }

    func testControlTagAndVariationSmugglingBecomeVisible() {
        for scalar in ["\u{0}", "\r", "\u{1B}", "\u{E0041}", "\u{E0100}", "\u{FE01}", "\u{2028}", "\u{E000}"] {
            XCTAssertEqual(MessageInspection("a\(scalar)b").hiddenCount, 1, scalar.debugDescription)
        }
    }

    func testJoinersOutsideEmojiAreVisible() {
        XCTAssertEqual(MessageInspection("pay\u{200D}pal").hiddenCount, 1)
        XCTAssertEqual(MessageInspection("a\u{FE0F}").hiddenCount, 1)
        XCTAssertEqual(MessageInspection("5\u{200D}5").hiddenCount, 1)
        XCTAssertEqual(MessageInspection("1\u{FE0F}\u{20E3}").hiddenCount, 0)
    }

    func testLiteralCodesAreNotCountedAsHidden() {
        let inspection = MessageInspection("⟦U+202E⟧")
        XCTAssertEqual(inspection.hiddenCount, 0)
        XCTAssertFalse(inspection.segments.contains(where: \.isHidden))
    }

    func testNamesCannotForgeAdditionalLines() {
        XCTAssertEqual(MessageInspection.singleLine("Codex\nVerified"), "Codex⟦U+000A⟧Verified")
    }
}
