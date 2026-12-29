import Foundation
import LorybirdProtocol

/// Bounded synchronization between socket worker and the main-queue VM owner.
final class ManagementReceipt: @unchecked Sendable {
    private let lock = NSLock()
    private let signal = DispatchSemaphore(value: 0)
    private var reply: Reply?
    private var abandoned = false
    func claim() -> Bool { lock.lock(); defer { lock.unlock() }; return !abandoned }
    func complete(_ reply: Reply) { lock.lock(); self.reply = reply; lock.unlock(); signal.signal() }
    func wait(command: Command) -> Reply {
        guard signal.wait(timeout: .now() + 4) == .success else { lock.lock(); abandoned = true; lock.unlock(); return Reply(id: command.id, ok: false, message: "Owner UI did not acknowledge; poll status, do not retry blindly") }
        lock.lock(); defer { lock.unlock() }
        return reply ?? Reply(id: command.id, ok: false, message: "No management receipt")
    }
}
