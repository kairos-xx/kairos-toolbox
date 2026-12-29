/// Stable presentation derived from actual VM state, independent of color.
public enum MenuVMState: String, Sendable {
    case running = "Running"
    case paused = "Paused"
    case working = "Working"
    case stopped = "Stopped / not installed"
    case failed = "Failed"
    public static func resolve(phase: String, running: Bool, busy: Bool, paused: Bool) -> Self {
        if busy { return .working }
        if running { return .running }
        if paused { return .paused }
        if phase.lowercased().contains("error") || phase.lowercased().contains("failed") { return .failed }
        return .stopped
    }
}

/// Ratios only when denominators and counter identities are adequate.
public enum MenuUtilization {
    public static func fraction(used: UInt64, total: UInt64) -> Double? {
        guard total > 0, used <= total else { return nil }
        return Double(used) / Double(total)
    }
    public static func disk(capacity: Int64?, available: Int64?) -> Double? {
        guard let capacity, let available, capacity > 0, available >= 0, available <= capacity else { return nil }
        return fraction(used: UInt64(capacity - available), total: UInt64(capacity))
    }
    public static func cpu(previous: [UInt32]?, current: [UInt32]?) -> Double? {
        guard let previous, let current, previous.count == 4, current.count == 4, zip(previous, current).allSatisfy({ $0.0 <= $0.1 }) else { return nil }
        let deltas = zip(previous, current).map { UInt64($0.1 - $0.0) }
        return fraction(used: deltas[0] + deltas[1] + deltas[3], total: deltas.reduce(0, +))
    }
}

/// Dock visibility is presentation state, not guest or authorization state.
public enum WindowPresentation {
    public static func regular(visibleWindows: Int, modalDepth: Int, hidden: Bool) -> Bool {
        !hidden && (visibleWindows > 0 || modalDepth > 0)
    }
}
