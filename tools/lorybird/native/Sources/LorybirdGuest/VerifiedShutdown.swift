import AppKit
import ApplicationServices
import Foundation
import Darwin
import LorybirdProtocol

/// Fixed guest-local ordinary shutdown UI, never a caller-controlled action or script.
@MainActor enum VerifiedShutdown {
    private static func value(_ element: AXUIElement, _ attribute: CFString) -> CFTypeRef? {
        var result: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, attribute, &result) == .success else { return nil }
        return result
    }
    private static func element(_ value: CFTypeRef?) -> AXUIElement? {
        guard let value, CFGetTypeID(value) == AXUIElementGetTypeID() else { return nil }
        return unsafeBitCast(value, to: AXUIElement.self)
    }
    private static func children(_ item: AXUIElement, _ attribute: CFString = kAXChildrenAttribute as CFString) -> [AXUIElement] {
        (value(item, attribute) as? [AXUIElement]) ?? []
    }
    private static func text(_ item: AXUIElement, _ attribute: CFString) -> String {
        (value(item, attribute) as? String) ?? ""
    }
    private static func matches(_ item: AXUIElement, role: String, titles: Set<String>) -> Bool {
        text(item, kAXRoleAttribute as CFString) == role && titles.contains(text(item, kAXTitleAttribute as CFString))
    }
    private static func descendants(_ root: AXUIElement) -> [AXUIElement] {
        var result = [AXUIElement](), queue = children(root).prefix(32).map { ($0, 1) }
        while !queue.isEmpty, result.count < 128 {
            let (item, depth) = queue.removeFirst(); result.append(item)
            if depth < 5 { queue += children(item).prefix(32).map { ($0, depth + 1) } }
        }
        return result
    }
    /// Locate the OS's real shutdown confirmation; refuse unrecognized or ambiguous UI.
    static func prepare(current: () -> Bool) async throws -> AXUIElement {
        guard AXIsProcessTrusted(), current(), let front = NSWorkspace.shared.frontmostApplication else { throw WireError.revoked }
        let app = AXUIElementCreateApplication(front.processIdentifier)
        guard let menuBar = element(value(app, kAXMenuBarAttribute as CFString)) else { throw WireError.invalid }
        let apple = children(menuBar).filter { matches($0, role: kAXMenuBarItemRole as String, titles: ["Apple", "Apple menu", ""]) }
        guard apple.count == 1, let menu = apple.first, current(), AXUIElementPerformAction(menu, kAXPressAction as CFString) == .success else { throw WireError.invalid }
        let deadline = Date().addingTimeInterval(3)
        var chosen: AXUIElement?
        while Date() < deadline, current() {
            let items = descendants(menu).filter { matches($0, role: kAXMenuItemRole as String, titles: ["Shut Down…", "Shut Down..."]) }
            if items.count == 1 { chosen = items.first; break }
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        guard let chosen, current(), AXUIElementPerformAction(chosen, kAXPressAction as CFString) == .success else { throw WireError.invalid }
        return try await confirmation(current: current)
    }
    private static func confirmation(current: () -> Bool) async throws -> AXUIElement {
        let dialogDeadline = Date().addingTimeInterval(5)
        while Date() < dialogDeadline, current() {
            let candidates = NSWorkspace.shared.runningApplications.filter { $0.bundleIdentifier == "com.apple.loginwindow" || $0.bundleIdentifier == "com.apple.SystemUIServer" }
            for candidate in candidates {
                let system = AXUIElementCreateApplication(candidate.processIdentifier)
                let windows = children(system, kAXWindowsAttribute as CFString)
                for window in windows {
                    let nodes = [window] + descendants(window)
                    let question = nodes.contains { item in
                        [kAXValueAttribute, kAXTitleAttribute, kAXDescriptionAttribute].contains { attribute in
                            text(item, attribute as CFString).split(whereSeparator: { $0.isWhitespace }).joined(separator: " ") == "Are you sure you want to shut down your computer now?"
                        }
                    }
                    let buttons = nodes.filter { matches($0, role: kAXButtonRole as String, titles: ["Shut Down"]) }
                    if question, buttons.count == 1, let button = buttons.first { return button }
                }
            }
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        throw WireError.timeout
    }
    /// Launch only this signed guest helper in a new session with no Terminal file descriptors.
    /// It is short-lived, has no generic command surface, and waits for the foreground parent to exit.
    static func launchFinalizer(root: URL, bridge: BridgeDirectory, offer: GuestEnrollmentOffer, command: Command) throws {
        let executable = URL(fileURLWithPath: CommandLine.arguments[0]).standardizedFileURL
        guard executable.path.hasPrefix("/"), executable.path == executable.resolvingSymlinksInPath().path,
              FileManager.default.isExecutableFile(atPath: executable.path) else { throw WireError.invalid }
        let intent = VerifiedShutdownIntent(session: offer.session, instance: offer.instance, command: command.id, parentPID: getpid(), expiry: Date().addingTimeInterval(15))
        try bridge.write(intent, name: "shutdown-intent.json", max: 4096)
        do {
            var actions: posix_spawn_file_actions_t?, attributes: posix_spawnattr_t?
            guard posix_spawn_file_actions_init(&actions) == 0 else { throw WireError.io }
            defer { posix_spawn_file_actions_destroy(&actions) }
            guard posix_spawnattr_init(&attributes) == 0 else { throw WireError.io }
            defer { posix_spawnattr_destroy(&attributes) }
            guard posix_spawnattr_setflags(&attributes, Int16(POSIX_SPAWN_SETSID | POSIX_SPAWN_CLOEXEC_DEFAULT)) == 0,
                  posix_spawn_file_actions_addopen(&actions, STDIN_FILENO, "/dev/null", O_RDONLY, 0) == 0,
                  posix_spawn_file_actions_addopen(&actions, STDOUT_FILENO, "/dev/null", O_WRONLY, 0) == 0,
                  posix_spawn_file_actions_addopen(&actions, STDERR_FILENO, "/dev/null", O_WRONLY, 0) == 0 else { throw WireError.io }
            let arguments: [String] = [executable.path, "--finalize-verified-shutdown", root.path, intent.nonce.uuidString]
            let environment: [String] = ["PATH=/usr/bin:/bin:/usr/sbin:/sbin", "HOME=\(FileManager.default.homeDirectoryForCurrentUser.path)", "LANG=en_US.UTF-8"]
            var argv = arguments.map { strdup($0) }; var envp = environment.map { strdup($0) }
            defer { for pointer in argv + envp { free(pointer) } }
            guard argv.allSatisfy({ $0 != nil }), envp.allSatisfy({ $0 != nil }) else { throw WireError.io }
            argv.append(nil); envp.append(nil)
            var pid: pid_t = 0
            guard posix_spawn(&pid, executable.path, &actions, &attributes, &argv, &envp) == 0, pid > 0 else { throw WireError.io }
        } catch { bridge.remove("shutdown-intent.json"); throw error }
    }
    static func finalize(rootPath: String, nonce: UUID) async {
        // Bound this one-purpose child even if a system API blocks. No service or persistence.
        signal(SIGALRM, SIG_DFL); alarm(18); defer { alarm(0) }
        do {
            let root = URL(fileURLWithPath: rootPath, isDirectory: true).standardizedFileURL
            guard root.path == root.resolvingSymlinksInPath().path, root.lastPathComponent.hasPrefix("AgentBridge-"),
                  let session = UUID(uuidString: String(root.lastPathComponent.dropFirst(12))), getsid(0) == getpid(), isatty(STDIN_FILENO) == 0, isatty(STDOUT_FILENO) == 0, isatty(STDERR_FILENO) == 0 else { throw WireError.invalid }
            let bridge = try BridgeDirectory(url: root), intent = try bridge.read(VerifiedShutdownIntent.self, name: "shutdown-intent.json", max: 4096)
            guard intent.nonce == nonce, intent.session == session, getppid() == intent.parentPID || getppid() == 1 else { throw WireError.revoked }
            let current = {
                guard intent.valid(session: session, instance: intent.instance, command: intent.command, now: Date()),
                      (try? bridge.read(VerifiedShutdownIntent.self, name: "shutdown-intent.json", max: 4096)) == intent,
                      let lease = try? bridge.read(Lease.self, name: "lease.json", max: Bridge.maxRequest), lease.session == session, lease.expiry > Date(), lease.expiry.timeIntervalSinceNow <= 30 * 60 else { return false }
                return (try? bridge.read(GuestConsoleFence.self, name: "owner-fence.json", max: 4096)) == nil
            }
            guard current() else { throw WireError.revoked }
            try bridge.write(intent, name: "shutdown-claimed.json", max: 4096)
            while getppid() == intent.parentPID, current() { try await Task.sleep(nanoseconds: 100_000_000) }
            guard getppid() == 1, current(), AXIsProcessTrusted() else { throw WireError.revoked }
            // Give the original Terminal login shell time to finish without a foreground child.
            try await Task.sleep(nanoseconds: 800_000_000)
            let button = try await confirmation(current: current)
            guard current(), (try? bridge.read(VerifiedShutdownIntent.self, name: "shutdown-claimed.json", max: 4096)) == intent else { throw WireError.revoked }
            try bridge.write(intent, name: "shutdown-finalizer-ready.json", max: 4096)
            try confirm(button, current: current)
        } catch { return }
    }
    static func confirm(_ button: AXUIElement, current: () -> Bool) throws {
        guard current(), matches(button, role: kAXButtonRole as String, titles: ["Shut Down"]), AXUIElementPerformAction(button, kAXPressAction as CFString) == .success else { throw WireError.revoked }
    }
}
