import AppKit
import XCTest
@testable import ReviewInterface
@testable import ReviewModel

/// One review in a window that is never shown, driven by an adjustable clock.
@MainActor
final class ReviewHarness {
    private final class Clock { var now = SyntheticReview.referenceDate }

    let controller: ReviewViewController
    let window: NSWindow
    private(set) var decisions: [ReviewDecision] = []
    private(set) var announcements: [String] = []
    private let clock = Clock()

    var now: Date {
        get { clock.now }
        set { clock.now = newValue }
    }

    init(
        _ request: ReviewRequest,
        appearance: NSAppearance.Name = .aqua,
        width: CGFloat = 560
    ) {
        let clock = clock
        controller = ReviewViewController(
            request: request,
            clock: { clock.now },
            formatter: ExpiryFormatter(locale: Locale(identifier: "en_GB"), timeZone: .gmt)
        )
        window = ReviewSnapshot.window(for: controller, appearance: appearance, width: width)
        controller.onDecision = { [weak self] in self?.decisions.append($0) }
        controller.announce = { [weak self] in self?.announcements.append($0) }
        controller.viewDidAppear()
    }

    convenience init(_ state: SyntheticReview, appearance: NSAppearance.Name = .aqua, width: CGFloat = 560) {
        self.init(state.request, appearance: appearance, width: width)
    }

    /// Sends a key the way AppKit does: key equivalents first, then the focused view.
    func press(_ characters: String, code: UInt16, modifiers: NSEvent.ModifierFlags = []) throws {
        let event = try XCTUnwrap(NSEvent.keyEvent(
            with: .keyDown,
            location: .zero,
            modifierFlags: modifiers,
            timestamp: 0,
            windowNumber: window.windowNumber,
            context: nil,
            characters: characters,
            charactersIgnoringModifiers: characters,
            isARepeat: false,
            keyCode: code
        ))
        if !window.performKeyEquivalent(with: event) { window.firstResponder?.keyDown(with: event) }
    }

    func close() {
        controller.viewWillDisappear()
        window.close()
    }
}

extension NSView {
    /// This view and everything visible below it.
    var visibleTree: [NSView] {
        isHidden ? [] : [self] + subviews.flatMap(\.visibleTree)
    }
}

/// One element as assistive technology receives it.
struct AccessibleElement: Equatable {
    let role: String
    let label: String
    let value: String
    let help: String
}

extension NSAccessibilityProtocol {
    /// The accessibility tree below this element, in reading order.
    @MainActor
    var accessibleTree: [AccessibleElement] {
        let element = AccessibleElement(
            role: accessibilityRole()?.rawValue ?? "",
            label: accessibilityLabel() ?? accessibilityTitle() ?? "",
            value: accessibilityValue() as? String ?? "",
            help: accessibilityHelp() ?? ""
        )
        let children = (accessibilityChildren() ?? []).compactMap { $0 as? any NSAccessibilityProtocol }
        return [element] + children.flatMap(\.accessibleTree)
    }
}
