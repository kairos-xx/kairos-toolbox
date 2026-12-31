import AppKit
import ReviewModel

/// Meaning of a status line. Every tone has its own icon, so color is never alone.
enum StatusTone {
    case neutral
    case positive
    case caution
    case critical

    var color: NSColor {
        switch self {
        case .neutral: ReviewPalette.supporting
        case .positive: ReviewPalette.positive
        case .caution: ReviewPalette.caution
        case .critical: ReviewPalette.critical
        }
    }

    var symbol: String {
        switch self {
        case .neutral: "info.circle"
        case .positive: "checkmark.seal.fill"
        case .caution: "exclamationmark.triangle.fill"
        case .critical: "xmark.octagon.fill"
        }
    }
}

extension NSControl {
    /// Removes a decorative control from the accessibility tree.
    ///
    /// AppKit exposes a control through its cell, so hiding the view has no effect.
    func hideFromAccessibility() {
        cell?.setAccessibilityElement(false)
    }
}

/// Creates a wrapping label that VoiceOver lists as a heading.
@MainActor
func makeHeading(font: NSFont) -> NSTextField {
    let label = makeLabel(font: font)
    label.cell?.setAccessibilityRole(NSAccessibility.Role(rawValue: "AXHeading"))
    return label
}

/// Creates a wrapping, selectable label.
@MainActor
func makeLabel(font: NSFont, color: NSColor = ReviewPalette.primary) -> NSTextField {
    let label = NSTextField(wrappingLabelWithString: "")
    label.font = font
    label.textColor = color
    label.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
    label.setContentCompressionResistancePriority(.required, for: .vertical)
    label.setContentHuggingPriority(.required, for: .vertical)
    return label
}

/// An icon aligned with the first line of wrapping text.
final class StatusLine: NSView {
    private let icon = NSImageView()
    private let label: NSTextField

    /// Current text, for tests and composed accessibility labels.
    var text: String { label.stringValue }

    init(font: NSFont) {
        label = makeLabel(font: font)
        super.init(frame: .zero)
        icon.symbolConfiguration = NSImage.SymbolConfiguration(pointSize: font.pointSize, weight: .regular)
        icon.hideFromAccessibility()
        for child in [icon, label] {
            child.translatesAutoresizingMaskIntoConstraints = false
            addSubview(child)
        }
        NSLayoutConstraint.activate([
            icon.centerXAnchor.constraint(equalTo: leadingAnchor, constant: 8),
            icon.centerYAnchor.constraint(equalTo: label.firstBaselineAnchor, constant: -font.capHeight / 2),
            label.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 22),
            label.trailingAnchor.constraint(equalTo: trailingAnchor),
            label.topAnchor.constraint(equalTo: topAnchor),
            label.bottomAnchor.constraint(equalTo: bottomAnchor)
        ])
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { nil }

    /// Shows a status. The icon always carries the tone; text is tinted only when asked.
    func show(_ text: String, tone: StatusTone, symbol: String? = nil, tintsText: Bool = false) {
        label.stringValue = text
        label.textColor = tintsText ? tone.color : ReviewPalette.supporting
        icon.image = NSImage(systemSymbolName: symbol ?? tone.symbol, accessibilityDescription: nil)
        icon.contentTintColor = tone.color
    }
}

/// One labelled fact: a value, its evidence and an optional exact identifier.
final class FactView: NSStackView {
    private let value = makeLabel(font: .systemFont(ofSize: 13, weight: .semibold))
    private let status = StatusLine(font: .systemFont(ofSize: 12))
    private let identifierLabel = makeLabel(
        font: .monospacedSystemFont(ofSize: 11, weight: .regular),
        color: ReviewPalette.supporting
    )
    private let name: String

    init(name: String) {
        self.name = name
        super.init(frame: .zero)
        orientation = .vertical
        alignment = .leading
        spacing = 2
        for line in [value, status, identifierLabel] {
            addArrangedSubview(line)
            line.widthAnchor.constraint(equalTo: widthAnchor).isActive = true
        }
        setAccessibilityElement(true)
        setAccessibilityRole(.group)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { nil }

    func show(value text: String, detail: String, tone: StatusTone, symbol: String? = nil, identifier: String? = nil) {
        value.stringValue = text
        status.show(detail, tone: tone, symbol: symbol)
        identifierLabel.stringValue = identifier.map { "ID \($0)" } ?? ""
        identifierLabel.isHidden = identifier == nil
        let parts = [text, detail, identifier.map { "ID \($0)" }].compactMap(\.self)
        setAccessibilityLabel("\(name): \(parts.joined(separator: ". "))")
    }
}

/// Push button that Tab always reaches while it is enabled.
///
/// macOS leaves buttons out of the Tab order unless "Keyboard navigation" is on
/// in System Settings. A consequential decision should not depend on that.
final class DecisionButton: NSButton {
    override var acceptsFirstResponder: Bool { isEnabled }
    override var canBecomeKeyView: Bool { isEnabled && !isHiddenOrHasHiddenAncestor }
}

/// Read-only text view that takes part in the Tab order instead of trapping it.
final class MessageTextView: NSTextView {
    var focusChanged: ((Bool) -> Void)?

    override var canBecomeKeyView: Bool { true }

    override func becomeFirstResponder() -> Bool {
        let accepted = super.becomeFirstResponder()
        if accepted { focusChanged?(true) }
        return accepted
    }

    override func resignFirstResponder() -> Bool {
        let accepted = super.resignFirstResponder()
        if accepted { focusChanged?(false) }
        return accepted
    }

    override func keyDown(with event: NSEvent) {
        switch event.charactersIgnoringModifiers {
        case "\t": window?.selectNextKeyView(self)
        case "\u{19}": window?.selectPreviousKeyView(self)
        default: super.keyDown(with: event)
        }
    }
}

/// Scrollable box that shows the exact message.
final class MessageView: NSBox {
    let textView: MessageTextView
    private let scrollView = NSScrollView()
    private var shown: String?

    init() {
        let container = NSTextContainer(size: NSSize(width: 0, height: CGFloat.greatestFiniteMagnitude))
        container.widthTracksTextView = true
        let layout = NSLayoutManager()
        layout.addTextContainer(container)
        let storage = NSTextStorage()
        storage.addLayoutManager(layout)
        textView = MessageTextView(frame: .zero, textContainer: container)
        super.init(frame: .zero)
        boxType = .custom
        cornerRadius = 8
        fillColor = ReviewPalette.message
        contentViewMargins = NSSize(width: 2, height: 2)
        setAccessibilityElement(false)
        configureTextView()
        contentView = scrollView
        showFocus(false)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { nil }

    func show(_ inspection: MessageInspection) {
        guard inspection.display != shown else { return }
        shown = inspection.display
        let text = NSMutableAttributedString()
        for segment in inspection.segments {
            text.append(NSAttributedString(string: segment.text, attributes: Self.attributes(segment.isHidden)))
        }
        textView.textStorage?.setAttributedString(text)
        scrollToTop()
    }

    /// Reading starts at the first line, including after the first layout pass.
    func scrollToTop() {
        textView.setSelectedRange(NSRange(location: 0, length: 0))
        if let container = textView.textContainer { textView.layoutManager?.ensureLayout(for: container) }
        textView.scroll(.zero)
    }

    private func configureTextView() {
        textView.isEditable = false
        textView.isSelectable = true
        textView.isRichText = false
        textView.drawsBackground = false
        textView.isVerticallyResizable = true
        textView.isHorizontallyResizable = false
        textView.autoresizingMask = [.width]
        textView.maxSize = NSSize(width: CGFloat.greatestFiniteMagnitude, height: .greatestFiniteMagnitude)
        textView.textContainerInset = NSSize(width: 6, height: 8)
        textView.isAutomaticLinkDetectionEnabled = false
        textView.isAutomaticDataDetectionEnabled = false
        textView.setAccessibilityLabel("Exact message")
        textView.focusChanged = { [weak self] in self?.showFocus($0) }
        scrollView.documentView = textView
        scrollView.hasVerticalScroller = true
        scrollView.autohidesScrollers = true
        scrollView.drawsBackground = false
        scrollView.borderType = .noBorder
    }

    private func showFocus(_ isFocused: Bool) {
        borderColor = isFocused ? .controlAccentColor : ReviewPalette.outline
        borderWidth = isFocused ? 2 : 1
    }

    private static func attributes(_ isHidden: Bool) -> [NSAttributedString.Key: Any] {
        let font = NSFont.monospacedSystemFont(ofSize: 12, weight: isHidden ? .bold : .regular)
        return [.font: font, .foregroundColor: isHidden ? ReviewPalette.critical : ReviewPalette.primary]
    }
}
