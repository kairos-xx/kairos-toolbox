import AppKit
import XCTest
@testable import ReviewInterface
@testable import ReviewModel

/// What the reviewer sees and hears in every synthetic state.
@MainActor
final class ReviewPresentationTests: XCTestCase {
    override class func setUp() {
        super.setUp()
        MainActor.assumeIsolated { _ = NSApplication.shared }
    }

    func testEveryRequiredFactIsExposedInEveryState() {
        for state in SyntheticReview.allCases {
            let harness = ReviewHarness(state)
            defer { harness.close() }
            let controller = harness.controller
            let facts = [controller.sender, controller.recipient, controller.scope, controller.expiry]
            for (fact, name) in zip(facts, ["From", "To", "Scope", "Expires"]) {
                XCTAssertEqual(fact.accessibilityRole(), .group)
                XCTAssertTrue(fact.accessibilityLabel()?.hasPrefix("\(name): ") == true, state.rawValue)
            }
            XCTAssertEqual(controller.messageView.textView.accessibilityLabel(), "Exact message")
            XCTAssertEqual(controller.messageView.textView.string, MessageInspection(state.request.message).display)
            XCTAssertFalse(controller.channelTitle.text.isEmpty)
            XCTAssertTrue(controller.banner.text.hasPrefix("Synthetic preview."))
            XCTAssertFalse(controller.banner.isHiddenOrHasHiddenAncestor)
        }
    }

    func testAccessibilityTreeReadsInOrderWithoutNoise() throws {
        for state in SyntheticReview.allCases {
            let harness = ReviewHarness(state)
            defer { harness.close() }
            let tree = harness.controller.view.accessibleTree
            XCTAssertFalse(tree.contains { $0.role == "AXImage" }, "\(state.rawValue): icons are decorative")
            XCTAssertFalse(tree.contains { ["From", "To", "Scope", "Expires"].contains($0.value) }, state.rawValue)
            XCTAssertEqual(
                tree.filter { $0.role == "AXHeading" }.map(\.value),
                [harness.controller.heading.stringValue, "Exact message"],
                state.rawValue
            )
            XCTAssertEqual(
                tree.filter { $0.role == "AXButton" }.map(\.label),
                ["Decline", "Authorize with Touch ID"],
                state.rawValue
            )
            let landmarks = ["Connection: ", "From: ", "To: ", "Scope: ", "Expires: ", "Exact message", "Decline", "Authorize"]
            let positions = try landmarks.map { landmark in
                try XCTUnwrap(tree.firstIndex { $0.label.hasPrefix(landmark) }, "\(state.rawValue): \(landmark)")
            }
            XCTAssertEqual(positions, positions.sorted(), "\(state.rawValue): reading order")
        }
    }

    func testAVerifiedChannelIsAlwaysLabelledSynthetic() {
        for state in SyntheticReview.allCases {
            let harness = ReviewHarness(state)
            defer { harness.close() }
            guard case .verified = state.request.channel else { continue }
            XCTAssertEqual(harness.controller.channelTitle.text, "Channel verified (synthetic)")
        }
    }

    func testDisabledAuthorizeExplainsEveryReason() throws {
        let harness = ReviewHarness(.noVerifiedChannel)
        defer { harness.close() }
        let button = harness.controller.authorizeButton
        // AppKit exposes a button through its cell.
        XCTAssertEqual(button.cell?.accessibilityRole(), .button)
        XCTAssertEqual(button.cell?.accessibilityTitle(), "Authorize with Touch ID")
        XCTAssertEqual(button.cell?.isAccessibilityEnabled(), false)
        let help = try XCTUnwrap(button.accessibilityHelp())
        for blocker in ReviewPolicy.evaluate(harness.controller.request, at: harness.now).blockers {
            XCTAssertTrue(help.contains(blocker.explanation), blocker.explanation)
        }
        XCTAssertEqual(harness.controller.guidance.text, AuthorizationBlocker.channelUnavailable.explanation)
    }

    func testOutcomesNeverClaimDelivery() {
        for state in SyntheticReview.allCases {
            let harness = ReviewHarness(state)
            defer { harness.close() }
            let copy = harness.window.contentView?.visibleTree
                .compactMap { ($0 as? NSTextField)?.stringValue.lowercased() }.joined(separator: " ") ?? ""
            for claim in ["delivered", "was sent", "has been sent", "received your"] {
                XCTAssertFalse(copy.contains(claim), "\(state.rawValue): \(claim)")
            }
        }
        let authorized = ReviewHarness(.authorized)
        defer { authorized.close() }
        XCTAssertTrue(authorized.controller.guidance.text.contains("Delivery isn’t confirmed"))
    }

    func testNoTextIsClippedAtAnySupportedWidth() {
        var requests = SyntheticReview.allCases.map { ($0.rawValue, $0.request) }
        var long = SyntheticReview.senderUnverified.request
        long.sender.name = String(repeating: "Very long agent name ", count: 8)
        long.recipient.identifier = String(repeating: "a1b2c3d4", count: 16)
        requests.append(("long-values", long))
        for (name, request) in requests {
            for width in [480, 560, 900] as [CGFloat] {
                let harness = ReviewHarness(request, width: width)
                defer { harness.close() }
                XCTAssertFalse(harness.window.contentView?.hasAmbiguousLayout ?? true)
                for case let label as NSTextField in harness.window.contentView?.visibleTree ?? [] {
                    let text = "\(name) at \(width): \(label.stringValue)"
                    let bounds = NSRect(x: 0, y: 0, width: label.bounds.width, height: .greatestFiniteMagnitude)
                    let needed = label.cell?.cellSize(forBounds: bounds) ?? .zero
                    XCTAssertGreaterThanOrEqual(label.bounds.height + 0.5, needed.height, text)
                    XCTAssertGreaterThan(label.bounds.width, 20, text)
                    let frame = label.convert(label.bounds, to: nil)
                    XCTAssertTrue(NSRect(x: 0, y: 0, width: width, height: 5_000).contains(frame), text)
                }
            }
        }
    }

    func testLongestMessageScrollsInsteadOfPushingControlsAway() {
        let short = ReviewHarness(.verifiedChannel)
        defer { short.close() }
        var request = SyntheticReview.verifiedChannel.request
        request.message = String(repeating: "line\n", count: ReviewPolicy.messageBudget / 5)
        let long = ReviewHarness(request)
        defer { long.close() }
        XCTAssertEqual(long.controller.view.fittingSize.height, short.controller.view.fittingSize.height)
        let textView = long.controller.messageView.textView
        XCTAssertGreaterThan(textView.frame.height, textView.visibleRect.height)
        XCTAssertEqual(textView.visibleRect.minY, 0, "Review starts at the first line")
        textView.scrollToEndOfDocument(nil)
        XCTAssertGreaterThan(textView.visibleRect.minY, 0)
        long.controller.refresh()
        XCTAssertGreaterThan(textView.visibleRect.minY, 0, "A clock tick keeps the reading position")
        request.message += "x"
        long.controller.show(request)
        XCTAssertEqual(textView.visibleRect.minY, 0, "A new message starts at the first line")
    }

    func testTextAndIconsMeetContrastInEveryAppearance() throws {
        for appearance in ReviewSnapshot.appearances {
            let resolved = try XCTUnwrap(NSAppearance(named: appearance.value))
            for surface in ReviewPalette.surfaces {
                for foreground in ReviewPalette.foregrounds {
                    let ratio = try contrast(foreground, on: surface, in: resolved)
                    XCTAssertGreaterThanOrEqual(ratio, 4.5, "\(appearance.name): \(foreground) on \(surface)")
                }
            }
        }
    }

    func testLightAndDarkRenderDifferentlyInEveryState() throws {
        for state in SyntheticReview.allCases {
            let luminance = try [NSAppearance.Name.aqua, .darkAqua].map { appearance in
                let harness = ReviewHarness(state, appearance: appearance)
                defer { harness.close() }
                let bitmap = try XCTUnwrap(ReviewSnapshot.bitmap(of: harness.window))
                let corner = bitmap.colorAt(x: 4, y: bitmap.pixelsHigh - 4)
                return self.luminance(try XCTUnwrap(corner?.usingColorSpace(.sRGB)))
            }
            XCTAssertGreaterThan(luminance[0], 0.8, state.rawValue)
            XCTAssertLessThan(luminance[1], 0.1, state.rawValue)
        }
    }

    private func contrast(_ top: NSColor, on bottom: NSColor, in appearance: NSAppearance) throws -> CGFloat {
        var pair: (NSColor, NSColor)?
        appearance.performAsCurrentDrawingAppearance {
            guard let top = top.usingColorSpace(.sRGB), let bottom = bottom.usingColorSpace(.sRGB) else { return }
            let mixed = bottom.blended(withFraction: top.alphaComponent, of: top.withAlphaComponent(1)) ?? top
            pair = (mixed, bottom)
        }
        let (first, second) = try XCTUnwrap(pair)
        let values = [luminance(first), luminance(second)].sorted()
        return (values[1] + 0.05) / (values[0] + 0.05)
    }

    private func luminance(_ color: NSColor) -> CGFloat {
        let linear = [color.redComponent, color.greenComponent, color.blueComponent].map {
            $0 <= 0.04045 ? $0 / 12.92 : pow(($0 + 0.055) / 1.055, 2.4)
        }
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
    }
}
