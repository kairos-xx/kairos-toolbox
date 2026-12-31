import AppKit

/// Text and status colors that keep at least 4.5:1 contrast in every appearance.
///
/// `secondaryLabelColor` and the bright system colors fall below that ratio on
/// a light window, so supporting text and status icons use these instead.
enum ReviewPalette {
    static let primary = NSColor.labelColor
    static let supporting = dynamic("supporting", light: (0.29, 0.29, 0.31), dark: (0.76, 0.76, 0.78))
    static let positive = dynamic("positive", light: (0.05, 0.40, 0.18), dark: (0.42, 0.86, 0.53))
    static let caution = dynamic("caution", light: (0.51, 0.29, 0.00), dark: (1.00, 0.76, 0.35))
    static let critical = dynamic("critical", light: (0.68, 0.10, 0.08), dark: (1.00, 0.58, 0.54))
    static let window = NSColor.windowBackgroundColor
    static let card = dynamic("card", light: (0.95, 0.95, 0.96), dark: (0.20, 0.20, 0.21))
    static let message = NSColor.textBackgroundColor
    static let outline = NSColor.separatorColor

    /// Text and status colors, for contrast checks.
    static let foregrounds = [primary, supporting, positive, caution, critical]
    /// Surfaces that text is placed on, for contrast checks.
    static let surfaces = [window, card, message]

    private typealias Components = (red: CGFloat, green: CGFloat, blue: CGFloat)

    private static func dynamic(_ name: String, light: Components, dark: Components) -> NSColor {
        NSColor(name: "AgentBridgeReview.\(name)") { appearance in
            let isDark = appearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
            let components = isDark ? dark : light
            return NSColor(
                srgbRed: components.red,
                green: components.green,
                blue: components.blue,
                alpha: 1
            )
        }
    }
}
