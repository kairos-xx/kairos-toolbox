import Foundation

/// Non-secret owner preference; authorization still requires a fresh local session and exact current identity.
public struct RememberedOwnerPolicy: Codable, Equatable, Sendable {
    public let uid: UInt32
    public let appIdentity: String
    public let instanceIDs: Set<UUID>
    public let autoConsoleIDs: Set<UUID>
    public init(uid: UInt32, appIdentity: String, instanceIDs: Set<UUID>, autoConsoleIDs: Set<UUID>) {
        self.uid = uid; self.appIdentity = appIdentity; self.instanceIDs = instanceIDs; self.autoConsoleIDs = autoConsoleIDs
    }
    public func valid(uid: UInt32, appIdentity: String) -> Bool {
        self.uid == uid && self.appIdentity == appIdentity && !appIdentity.isEmpty && !instanceIDs.isEmpty && instanceIDs.count <= 64 && autoConsoleIDs.isSubset(of: instanceIDs)
    }
    public func contains(target: String) -> Bool {
        let value = target.lowercased()
        return instanceIDs.filter { $0.uuidString.lowercased() == value || String($0.uuidString.prefix(8)).lowercased() == value }.count == 1
    }
    public func allows(command: Command, current: UUID?, ownerInput: Bool) -> Bool {
        if command.operation == .list { return true }
        if command.operation == .snapshot, command.snapshot?.action == "list" { return true }
        guard let target = command.target, contains(target: target) else { return false }
        if command.operation == .select || command.operation == .start { return !ownerInput }
        guard let current, instanceIDs.contains(current), current.uuidString.lowercased() == target.lowercased() || String(current.uuidString.prefix(8)).lowercased() == target.lowercased() else { return false }
        switch command.operation {
        case .status, .telemetry: return true
        case .stop: return !ownerInput
        case .snapshot: return !ownerInput && command.snapshot?.action == "create"
        default: return false
        }
    }
    public func autoConsole(instance: UUID) -> Bool { autoConsoleIDs.contains(instance) }
}
