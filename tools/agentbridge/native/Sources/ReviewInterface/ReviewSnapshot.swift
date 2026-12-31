import AppKit
import ReviewModel

/// Draws controls as they look in the active window, without taking focus.
private final class SnapshotWindow: NSWindow {
    override var isKeyWindow: Bool { true }
    override var isMainWindow: Bool { true }
}

/// Renders a review off screen, for visual evidence and rendering tests.
@MainActor
package enum ReviewSnapshot {
    /// Appearances that the interface has to support.
    package static let appearances: [(name: String, value: NSAppearance.Name)] = [
        ("light", .aqua),
        ("dark", .darkAqua),
        ("light-contrast", .accessibilityHighContrastAqua),
        ("dark-contrast", .accessibilityHighContrastDarkAqua)
    ]

    /// Places a review in a window that is never shown.
    package static func window(
        for controller: ReviewViewController,
        appearance: NSAppearance.Name,
        width: CGFloat = 560
    ) -> NSWindow {
        let window = SnapshotWindow(
            contentRect: NSRect(x: 0, y: 0, width: width, height: 100),
            styleMask: [.titled, .resizable],
            backing: .buffered,
            defer: false
        )
        window.isReleasedWhenClosed = false
        window.appearance = NSAppearance(named: appearance)
        let background = NSBox()
        background.boxType = .custom
        background.borderWidth = 0
        background.fillColor = ReviewPalette.window
        background.contentViewMargins = .zero
        window.contentView = background
        let content = controller.view
        content.translatesAutoresizingMaskIntoConstraints = false
        background.addSubview(content)
        NSLayoutConstraint.activate([
            content.leadingAnchor.constraint(equalTo: background.leadingAnchor),
            content.trailingAnchor.constraint(equalTo: background.trailingAnchor),
            content.topAnchor.constraint(equalTo: background.topAnchor),
            content.bottomAnchor.constraint(equalTo: background.bottomAnchor),
            content.widthAnchor.constraint(equalToConstant: width)
        ])
        window.layoutIfNeeded()
        window.setContentSize(NSSize(width: width, height: content.fittingSize.height))
        window.layoutIfNeeded()
        return window
    }

    /// Draws the window's content into a bitmap.
    package static func bitmap(of window: NSWindow) -> NSBitmapImageRep? {
        guard let view = window.contentView,
              let bitmap = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return nil }
        view.cacheDisplay(in: view.bounds, to: bitmap)
        return bitmap
    }
}
