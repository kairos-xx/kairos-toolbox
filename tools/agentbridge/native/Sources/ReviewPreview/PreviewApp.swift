import AppKit
import ReviewInterface
import ReviewModel

/// Interactive gallery of synthetic states. It holds no authority and sends nothing.
@MainActor
final class PreviewApp: NSObject, NSApplicationDelegate {
    private let states = NSPopUpButton()
    private let appearances = NSSegmentedControl(
        labels: ["System", "Light", "Dark"],
        trackingMode: .selectOne,
        target: nil,
        action: nil
    )
    private let review = ReviewViewController(request: SyntheticReview.noVerifiedChannel.request(relativeTo: Date()))
    private var window: NSWindow?

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.mainMenu = makeMenu()
        review.onDecision = { [weak self] in self?.apply($0) }
        let window = NSWindow(contentViewController: review)
        window.title = "AgentBridge Review Preview"
        window.styleMask = [.titled, .closable, .miniaturizable, .resizable]
        window.contentMinSize = NSSize(width: 480, height: 540)
        window.setContentSize(NSSize(width: 560, height: 640))
        window.addTitlebarAccessoryViewController(makePicker())
        window.center()
        window.makeKeyAndOrderFront(nil)
        self.window = window
        NSApp.activate()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    /// Shows the synthetic outcome of a decision; no prompt or delivery follows.
    private func apply(_ decision: ReviewDecision) {
        var request = decision.request
        request.phase = decision.action == .decline ? .declined : .authorized
        review.show(request)
    }

    @objc private func selectState() {
        review.show(SyntheticReview.allCases[states.indexOfSelectedItem].request(relativeTo: Date()))
    }

    @objc private func selectAppearance() {
        let names: [NSAppearance.Name?] = [nil, .aqua, .darkAqua]
        NSApp.appearance = names[appearances.selectedSegment].flatMap(NSAppearance.init(named:))
    }

    private func makePicker() -> NSTitlebarAccessoryViewController {
        states.addItems(withTitles: SyntheticReview.allCases.map(\.title))
        states.target = self
        states.action = #selector(selectState)
        states.setAccessibilityLabel("Synthetic state")
        appearances.selectedSegment = 0
        appearances.target = self
        appearances.action = #selector(selectAppearance)
        appearances.setAccessibilityLabel("Appearance")
        let stack = NSStackView(views: [states, appearances])
        stack.distribution = .equalSpacing
        stack.edgeInsets = NSEdgeInsets(top: 6, left: 20, bottom: 8, right: 20)
        let controller = NSTitlebarAccessoryViewController()
        controller.view = stack
        controller.layoutAttribute = .bottom
        return controller
    }

    private func makeMenu() -> NSMenu {
        let app = NSMenu()
        app.addItem(withTitle: "Quit AgentBridge Review Preview", action: #selector(NSApplication.terminate), keyEquivalent: "q")
        let edit = NSMenu(title: "Edit")
        edit.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        let windowMenu = NSMenu(title: "Window")
        windowMenu.addItem(withTitle: "Close", action: #selector(NSWindow.performClose), keyEquivalent: "w")
        let main = NSMenu()
        for submenu in [app, edit, windowMenu] {
            let item = NSMenuItem()
            item.submenu = submenu
            main.addItem(item)
        }
        return main
    }
}
