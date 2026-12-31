import AppKit
import ReviewModel

/// The owner's intent for the exact request that was on screen.
///
/// This is not an authorization. The package never opens a Touch ID prompt,
/// contacts a mailbox or sends anything; a host would have to do that.
public struct ReviewDecision: Equatable, Sendable {
    /// The control the owner used.
    public enum Action: Equatable, Sendable {
        case decline
        case authorizeWithTouchID
    }

    /// Chosen action.
    public let action: Action
    /// The request exactly as displayed.
    public let request: ReviewRequest
}

/// Native review of one message before it may be sent.
@MainActor
public final class ReviewViewController: NSViewController {
    /// Receives a decision only while the matching control is available.
    public var onDecision: ((ReviewDecision) -> Void)?

    /// The request on screen.
    public private(set) var request: ReviewRequest

    let banner = StatusLine(font: .systemFont(ofSize: 12, weight: .medium))
    let heading = makeHeading(font: .systemFont(ofSize: 17, weight: .semibold))
    let channelTitle = StatusLine(font: .systemFont(ofSize: 13, weight: .semibold))
    let channelDetail = makeLabel(font: .systemFont(ofSize: 12), color: ReviewPalette.supporting)
    let sender = FactView(name: "From")
    let recipient = FactView(name: "To")
    let scope = FactView(name: "Scope")
    let expiry = FactView(name: "Expires")
    let messageHeading = makeHeading(font: .systemFont(ofSize: 13, weight: .semibold))
    let messageSummary = makeLabel(font: .systemFont(ofSize: 12), color: ReviewPalette.supporting)
    let hiddenWarning = StatusLine(font: .systemFont(ofSize: 12, weight: .medium))
    let messageView = MessageView()
    let guidance = StatusLine(font: .systemFont(ofSize: 12))
    let declineButton = DecisionButton(title: "Decline", target: nil, action: nil)
    let authorizeButton = DecisionButton(title: "Authorize with Touch ID", target: nil, action: nil)

    /// Speaks important changes. Replaced in tests.
    var announce: (String) -> Void = { _ in }

    private let channelCard = NSBox()
    private let clock: () -> Date
    private let formatter: ExpiryFormatter
    private var timer: Timer?
    private var lastGuidance: String?

    /// Creates a review.
    ///
    /// - Parameters:
    ///   - request: Request to display.
    ///   - clock: Source of the current time, used for expiry.
    ///   - formatter: Formats the expiry for the reviewer.
    public init(
        request: ReviewRequest,
        clock: @escaping () -> Date = { Date() },
        formatter: ExpiryFormatter = ExpiryFormatter()
    ) {
        self.request = request
        self.clock = clock
        self.formatter = formatter
        super.init(nibName: nil, bundle: nil)
        announce = { [weak self] in self?.postAnnouncement($0) }
    }

    @available(*, unavailable)
    public required init?(coder: NSCoder) { nil }

    override public func loadView() {
        configureControls()
        let content = NSStackView(views: [makeBanner(), makeBody()])
        content.orientation = .vertical
        content.alignment = .leading
        content.spacing = 0
        view = content
        NSLayoutConstraint.activate(
            content.arrangedSubviews.map { $0.widthAnchor.constraint(equalTo: content.widthAnchor) }
                + [content.widthAnchor.constraint(greaterThanOrEqualToConstant: 480)]
        )
        render()
    }

    override public func viewDidAppear() {
        super.viewDidAppear()
        view.window?.recalculateKeyViewLoop()
        connectKeyLoop()
        messageView.scrollToTop()
        view.window?.makeFirstResponder(messageView.textView)
        let timer = Timer(timeInterval: 1, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.refresh() }
        }
        timer.tolerance = 0.1
        RunLoop.main.add(timer, forMode: .common)
        self.timer = timer
    }

    override public func viewWillDisappear() {
        super.viewWillDisappear()
        timer?.invalidate()
        timer = nil
    }

    /// Replaces the request on screen.
    public func show(_ request: ReviewRequest) {
        self.request = request
        lastGuidance = nil
        refresh()
    }

    /// Re-evaluates time-dependent state.
    func refresh() {
        guard isViewLoaded else { return }
        render()
    }

    @objc private func decline() { decide(.decline) }

    @objc private func authorize() { decide(.authorizeWithTouchID) }

    /// Checks availability again at click time, so a stale control cannot act.
    private func decide(_ action: ReviewDecision.Action) {
        let availability = ReviewPolicy.evaluate(request, at: clock())
        let isAllowed = action == .decline ? availability.canDecline : availability.canAuthorize
        guard isAllowed else { return refresh() }
        onDecision?(ReviewDecision(action: action, request: request))
    }
}

// MARK: - Content

extension ReviewViewController {
    private func render() {
        let now = clock()
        let availability = ReviewPolicy.evaluate(request, at: now)
        heading.stringValue = "Review message to \(MessageInspection.singleLine(request.recipient.name))"
        renderChannel()
        renderParty(request.sender, in: sender)
        renderParty(request.recipient, in: recipient)
        renderScope()
        renderExpiry(formatter.describe(expiresAt: request.expiresAt, at: now))
        renderMessage()
        renderDecision(availability)
    }

    private func renderChannel() {
        let (title, detail, tone): (String, String, StatusTone) = switch request.channel {
        case .unavailable(let reason): ("No verified channel", reason, .caution)
        case .checking: ("Checking channel", "Authorization stays off until this finishes.", .neutral)
        case .revoked: ("Recipient revoked", "This recipient can no longer receive messages.", .critical)
        case .verified(let channel):
            (
                "Channel verified (synthetic)",
                "Test data. Checked for this recipient on \(formatter.moment(channel.verifiedAt)).",
                .positive
            )
        }
        channelTitle.show(
            title,
            tone: tone,
            symbol: request.channel == .checking ? "clock" : nil,
            tintsText: true
        )
        channelDetail.stringValue = detail
        channelCard.setAccessibilityLabel("Connection: \(title). \(detail)")
    }

    private func renderParty(_ party: Party, in view: FactView) {
        let (detail, tone): (String, StatusTone) = switch party.identity {
        case .verified(let evidence): (evidence, .positive)
        case .unverified(let reason): ("Not verified. \(reason)", .caution)
        }
        view.show(
            value: MessageInspection.singleLine(party.name),
            detail: detail,
            tone: tone,
            identifier: party.identifier.map(MessageInspection.singleLine)
        )
    }

    private func renderScope() {
        if let requested = request.scope {
            scope.show(value: requested.grants, detail: requested.excludes, tone: .neutral)
        } else {
            scope.show(value: "Not supplied", detail: "The request doesn’t say what it covers.", tone: .caution)
        }
    }

    private func renderExpiry(_ description: ExpiryDescription) {
        let (detail, tone): (String, StatusTone) = switch description.urgency {
        case .missing: ("The request has no deadline.", .caution)
        case .active: (description.relative ?? "", .neutral)
        case .soon: (description.relative ?? "", .caution)
        case .expired: (description.relative ?? "", .critical)
        }
        expiry.show(
            value: description.absolute,
            detail: detail,
            tone: tone,
            symbol: description.urgency == .active ? "clock" : nil
        )
    }

    private func renderMessage() {
        let inspection = MessageInspection(request.message)
        messageHeading.stringValue = "Exact message"
        let size = inspection.bytes == 1 ? "1 byte" : "\(inspection.bytes) bytes"
        messageSummary.stringValue = "\(size), \(inspection.lines == 1 ? "1 line" : "\(inspection.lines) lines")"
        let count = inspection.hiddenCount
        hiddenWarning.isHidden = count == 0
        hiddenWarning.show(
            count == 1
                ? "1 hidden character, shown as a code."
                : "\(count) hidden characters, shown as codes.",
            tone: .critical,
            symbol: "eye.trianglebadge.exclamationmark",
            tintsText: true
        )
        messageView.show(inspection)
        messageView.textView.setAccessibilityHelp(count == 0 ? nil : hiddenWarning.text)
    }

    private func renderDecision(_ availability: ReviewAvailability) {
        declineButton.isEnabled = availability.canDecline
        authorizeButton.isEnabled = availability.canAuthorize
        let (text, tone) = decisionGuidance(availability)
        guidance.show(text, tone: tone)
        authorizeButton.setAccessibilityHelp(
            availability.canAuthorize ? text : availability.blockers.map(\.explanation).joined(separator: " ")
        )
        authorizeButton.toolTip = availability.canAuthorize ? "Authorize (⌘↩)" : text
        if let button = view.window?.firstResponder as? NSButton, !button.isEnabled {
            view.window?.makeFirstResponder(messageView.textView)
        }
        if let lastGuidance, lastGuidance != text { announce(text) }
        lastGuidance = text
    }

    private func decisionGuidance(_ availability: ReviewAvailability) -> (String, StatusTone) {
        switch request.phase {
        case .declined: return ("You declined this request. The message won’t be sent.", .neutral)
        case .authorized: return ("You authorized this request. Delivery isn’t confirmed.", .neutral)
        case .pending, .awaitingTouchID: break
        }
        guard let blocker = availability.blockers.first else {
            return (
                "Touch ID confirms it’s you. It doesn’t verify the sender, the recipient or the channel.",
                .neutral
            )
        }
        return (blocker.explanation, blocker == .awaitingTouchID || blocker == .channelChecking ? .neutral : .caution)
    }

    private func postAnnouncement(_ text: String) {
        guard let window = view.window else { return }
        NSAccessibility.post(
            element: window,
            notification: .announcementRequested,
            userInfo: [.announcement: text, .priority: NSAccessibilityPriorityLevel.high.rawValue]
        )
    }
}

// MARK: - Layout

extension ReviewViewController {
    private func configureControls() {
        banner.show(
            "Synthetic preview. Nothing is sent, and Touch ID isn’t requested.",
            tone: .neutral,
            symbol: "testtube.2"
        )
        for button in [declineButton, authorizeButton] {
            button.bezelStyle = .push
            button.controlSize = .large
            button.target = self
            button.setContentCompressionResistancePriority(.required, for: .horizontal)
        }
        declineButton.action = #selector(decline)
        declineButton.keyEquivalent = "\u{1B}"
        declineButton.toolTip = "Decline (Esc)"
        declineButton.setAccessibilityHelp("Refuses this request. The message won’t be sent.")
        authorizeButton.action = #selector(authorize)
        authorizeButton.keyEquivalent = "\r"
        authorizeButton.keyEquivalentModifierMask = [.command]
        authorizeButton.image = NSImage(systemSymbolName: "touchid", accessibilityDescription: nil)
        authorizeButton.imagePosition = .imageLeading
        // Without this, VoiceOver reads the symbol's name instead of the title.
        authorizeButton.cell?.setAccessibilityLabel(authorizeButton.title)
    }

    private func connectKeyLoop() {
        messageView.textView.nextKeyView = declineButton
        declineButton.nextKeyView = authorizeButton
        authorizeButton.nextKeyView = messageView.textView
    }

    private func makeBanner() -> NSView {
        let box = NSBox()
        box.boxType = .custom
        box.borderWidth = 0
        box.fillColor = ReviewPalette.card
        box.contentViewMargins = .zero
        box.setAccessibilityElement(false)
        embed(banner, in: box, insets: NSEdgeInsets(top: 8, left: 20, bottom: 8, right: 20))
        return box
    }

    private func makeBody() -> NSView {
        let card = makeChannelCard()
        let facts = makeFacts()
        let messageHeader = NSStackView(views: [messageHeading, messageSummary])
        messageHeader.alignment = .firstBaseline
        messageHeader.distribution = .equalSpacing
        let buttons = NSStackView()
        buttons.setViews([declineButton, authorizeButton], in: .trailing)
        buttons.spacing = 12
        let message = NSStackView(views: [messageHeader, hiddenWarning, messageView])
        let decision = NSStackView(views: [guidance, buttons])
        for group in [message, decision] {
            group.orientation = .vertical
            group.alignment = .leading
        }
        message.spacing = 6
        decision.spacing = 12
        let body = NSStackView(views: [heading, card, facts, message, decision])
        body.orientation = .vertical
        body.alignment = .leading
        body.spacing = 16
        body.edgeInsets = NSEdgeInsets(top: 20, left: 20, bottom: 20, right: 20)
        let fullWidth: [NSView] = [heading, card, facts, message, decision]
        NSLayoutConstraint.activate(
            fullWidth.map { $0.widthAnchor.constraint(equalTo: body.widthAnchor, constant: -40) }
                + [messageHeader, hiddenWarning, messageView].map { $0.widthAnchor.constraint(equalTo: message.widthAnchor) }
                + [guidance, buttons].map { $0.widthAnchor.constraint(equalTo: decision.widthAnchor) }
                + [messageView.heightAnchor.constraint(greaterThanOrEqualToConstant: 112)]
        )
        messageView.setContentHuggingPriority(.defaultLow, for: .vertical)
        return body
    }

    private func makeChannelCard() -> NSView {
        channelCard.boxType = .custom
        channelCard.borderColor = ReviewPalette.outline
        channelCard.borderWidth = 1
        channelCard.cornerRadius = 8
        channelCard.fillColor = ReviewPalette.card
        channelCard.contentViewMargins = .zero
        channelCard.setAccessibilityElement(true)
        channelCard.setAccessibilityRole(.group)
        let stack = NSStackView(views: [channelTitle, channelDetail])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 2
        channelTitle.widthAnchor.constraint(equalTo: stack.widthAnchor).isActive = true
        embed(stack, in: channelCard, insets: NSEdgeInsets(top: 10, left: 12, bottom: 10, right: 12))
        return channelCard
    }

    private func makeFacts() -> NSView {
        let rows = [("From", sender), ("To", recipient), ("Scope", scope), ("Expires", expiry)].map(makeRow)
        let stack = NSStackView(views: rows)
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 10
        NSLayoutConstraint.activate(rows.map { $0.widthAnchor.constraint(equalTo: stack.widthAnchor) })
        return stack
    }

    /// The visible name is decorative for VoiceOver because the fact's label includes it.
    private func makeRow(name: String, fact: FactView) -> NSView {
        let label = makeLabel(font: .systemFont(ofSize: 13), color: ReviewPalette.supporting)
        label.stringValue = name
        label.hideFromAccessibility()
        let row = NSView()
        for child in [label, fact] {
            child.translatesAutoresizingMaskIntoConstraints = false
            row.addSubview(child)
        }
        NSLayoutConstraint.activate([
            label.leadingAnchor.constraint(equalTo: row.leadingAnchor),
            label.widthAnchor.constraint(equalToConstant: 56),
            label.topAnchor.constraint(equalTo: row.topAnchor),
            fact.leadingAnchor.constraint(equalTo: label.trailingAnchor, constant: 12),
            fact.trailingAnchor.constraint(equalTo: row.trailingAnchor),
            fact.topAnchor.constraint(equalTo: row.topAnchor),
            fact.bottomAnchor.constraint(equalTo: row.bottomAnchor)
        ])
        return row
    }

    private func embed(_ child: NSView, in box: NSBox, insets: NSEdgeInsets) {
        guard let container = box.contentView else { return }
        child.translatesAutoresizingMaskIntoConstraints = false
        container.addSubview(child)
        NSLayoutConstraint.activate([
            child.leadingAnchor.constraint(equalTo: container.leadingAnchor, constant: insets.left),
            child.trailingAnchor.constraint(equalTo: container.trailingAnchor, constant: -insets.right),
            child.topAnchor.constraint(equalTo: container.topAnchor, constant: insets.top),
            child.bottomAnchor.constraint(equalTo: container.bottomAnchor, constant: -insets.bottom)
        ])
    }
}
