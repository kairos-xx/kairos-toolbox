/// Makes characters that render as nothing, or reorder text, visible.
///
/// A reviewer approves what is on screen, so bidirectional overrides,
/// zero-width characters and other invisible code points are shown as codes.
public struct MessageInspection: Equatable, Sendable {
    /// A run of text that is either shown as written or as a visible code.
    public struct Segment: Equatable, Sendable {
        /// Text to display.
        public let text: String
        /// Whether `text` stands in for a hidden character.
        public let isHidden: Bool
    }

    /// Ordered display runs.
    public let segments: [Segment]
    /// Number of hidden characters found.
    public let hiddenCount: Int
    /// UTF-8 size of the original message.
    public let bytes: Int
    /// Number of lines in the original message.
    public let lines: Int

    /// Complete display text.
    public var display: String { segments.map(\.text).joined() }

    /// Inspects a multi-line message.
    public init(_ message: String) {
        self.init(message, allowing: ["\n", "\t"])
    }

    private init(_ message: String, allowing allowed: Set<Unicode.Scalar>) {
        let scalars = Array(message.unicodeScalars)
        var segments: [Segment] = []
        var visible = String.UnicodeScalarView()
        var hidden = 0
        for index in scalars.indices {
            let scalar = scalars[index]
            guard Self.isHidden(scalars, at: index, allowing: allowed) else {
                visible.append(scalar)
                continue
            }
            if !visible.isEmpty { segments.append(Segment(text: String(visible), isHidden: false)) }
            visible = String.UnicodeScalarView()
            segments.append(Segment(text: Self.code(for: scalar), isHidden: true))
            hidden += 1
        }
        if !visible.isEmpty { segments.append(Segment(text: String(visible), isHidden: false)) }
        self.segments = segments
        hiddenCount = hidden
        bytes = message.utf8.count
        lines = scalars.count { $0 == "\n" } + 1
    }

    /// Displays a name on one line, with line breaks shown as codes.
    public static func singleLine(_ name: String) -> String {
        MessageInspection(name, allowing: []).display
    }

    private static func code(for scalar: Unicode.Scalar) -> String {
        let digits = String(scalar.value, radix: 16, uppercase: true)
        return "⟦U+\(String(repeating: "0", count: max(0, 4 - digits.count)))\(digits)⟧"
    }

    private static func isHidden(
        _ scalars: [Unicode.Scalar],
        at index: Int,
        allowing allowed: Set<Unicode.Scalar>
    ) -> Bool {
        let scalar = scalars[index]
        if allowed.contains(scalar) { return false }
        let previous = index > 0 ? scalars[index - 1] : nil
        let next = index + 1 < scalars.count ? scalars[index + 1] : nil
        switch scalar.value {
        case 0x200D: return !(isEmojiPart(previous) && isEmojiPart(next))
        case 0xFE0F: return !(isEmojiPart(previous) || next?.value == 0x20E3)
        case 0xFE00...0xFE0E, 0xE0100...0xE01EF: return true
        case 0x115F, 0x1160, 0x2800, 0x3164, 0xFFA0: return true
        default: break
        }
        switch scalar.properties.generalCategory {
        case .control, .format, .lineSeparator, .paragraphSeparator, .privateUse, .surrogate, .unassigned:
            return true
        default:
            return false
        }
    }

    private static func isEmojiPart(_ scalar: Unicode.Scalar?) -> Bool {
        guard let scalar else { return false }
        return (scalar.properties.isEmoji && !scalar.isASCII) || scalar.value == 0xFE0F
    }
}
