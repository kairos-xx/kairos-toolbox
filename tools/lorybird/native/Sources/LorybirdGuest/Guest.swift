import Foundation
import AppKit
import ApplicationServices
import ScreenCaptureKit
import Darwin
import LorybirdProtocol

@main struct GuestAgent {
    @MainActor static func main() async {
        let args = CommandLine.arguments
        guard args.count >= 2, isVirtualized() else {
            print("Refused: run this helper manually inside the macOS guest, with the selected AgentBridge directory; optional execution policy must be approved inside the guest.")
            return
        }
        if args.count == 4, args[1] == "--finalize-verified-shutdown", let nonce = UUID(uuidString: args[3]) { await VerifiedShutdown.finalize(rootPath: args[2], nonce: nonce); return }
        if args.count == 3, args[1] == "--clipboard-only" { await ClipboardGuest.run(path: args[2]); return }
        let root = URL(fileURLWithPath: args[1], isDirectory: true).standardizedFileURL
        guard root.path == root.resolvingSymlinksInPath().path,
              root.lastPathComponent.hasPrefix("AgentBridge-"),
              let session = UUID(uuidString: String(root.lastPathComponent.dropFirst(12))) else { print("Refused invalid session directory"); return }
        do {
            let policy = try parsePolicy(Array(args.dropFirst(2)))
            let bridge = try BridgeDirectory(url: root)
            let offer = try? bridge.read(GuestEnrollmentOffer.self, name: "offer.json", max: Bridge.maxRequest)
            let deadline: Date
            if let offer {
                guard offer.session == session, offer.valid(at: Date()), (try? activeLease(bridge, session: session)) == nil else { throw WireError.revoked }
                deadline = offer.expiry
                print("Pending handoff for guest \(offer.instance.uuidString.prefix(8)). No active command lease exists; owner must release console after guest acceptance.")
            } else { deadline = try activeLease(bridge, session: session).expiry }
            print("Local agent session \(session.uuidString) consent deadline \(deadline). It can capture this guest's display, type, click and read/write this guest's clipboard. Type ALLOW to begin, or anything else to cancel.")
            guard readLine() == "ALLOW" else { return }
            var execution: GuestExecutionPolicy?
            if let policy {
                print("Optional guest file/cmd scope: workspace \(policy.directory.path); approved executables \(policy.allowedExecutables.sorted()). Exchange: \(policy.exchange?.path ?? "none"). Guest-to-host export: \(policy.allowPull ? "enabled" : "disabled"). Guest unified logs: \(policy.allowLogs ? "enabled" : "disabled"). SSH endpoint disclosure: \(policy.sshUser ?? "disabled"). This can modify guest files at the current guest UID, and approved tools may run arbitrary guest code. In a pending two-sided handoff this also permits one fixed ordinary guest shutdown after separate owner approval and successful developer-base verification. Type ALLOW EXEC to grant this scope, or anything else for display-only access.")
                if readLine() == "ALLOW EXEC" { execution = policy }
            }
            if let offer {
                // Prompt while the real owner console is still attached, not after its release.
                let options = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary
                _ = AXIsProcessTrustedWithOptions(options)
                if !CGPreflightScreenCaptureAccess() { _ = CGRequestScreenCaptureAccess() }
                print("Optional guest OS permissions: Accessibility \(AXIsProcessTrusted() ? "granted" : "not granted"), Screen Recording \(CGPreflightScreenCaptureAccess() ? "granted" : "not granted"). You may deny either; resulting GUI actions will remain unavailable.")
                let receipt = GuestEnrollmentAcceptance(offer: offer, execution: execution != nil, workspace: execution?.directory.path, executables: execution?.allowedExecutables.sorted() ?? [], exchange: execution?.exchange?.path, allowPull: execution?.allowPull ?? false, allowLogs: execution?.allowLogs ?? false, sshUser: execution?.sshUser, allowVerifiedShutdown: execution != nil)
                guard receipt.valid(for: offer, at: Date()) else { throw WireError.revoked }
                try bridge.write(receipt, name: "accepted.json", max: Bridge.maxRequest)
                print("Guest consent recorded. Waiting for owner to explicitly release console and activate the exact session.")
                var frozenReview: GuestEnrollmentReview?
                var activation: GuestEnrollmentActivation?
                while activation == nil {
                    // Read a fresh activation first; it may have arrived just before the fixed review deadline.
                    if let review = frozenReview, let lease = try? activeLease(bridge, session: session),
                       let candidate = try? bridge.read(GuestEnrollmentActivation.self, name: "activation.json", max: Bridge.maxRequest), candidate.matches(review, lease: lease) {
                        activation = candidate; break
                    }
                    guard Date() < offer.hardExpiry, (try? bridge.read(GuestEnrollmentOffer.self, name: "offer.json", max: Bridge.maxRequest)) == offer,
                          (try? bridge.read(GuestEnrollmentAcceptance.self, name: "accepted.json", max: Bridge.maxRequest)) == receipt else { throw WireError.revoked }
                    if let review = try? bridge.read(GuestEnrollmentReview.self, name: "review.json", max: Bridge.maxRequest) {
                        guard review.matches(receipt), frozenReview == nil || frozenReview == review else { throw WireError.revoked }
                        if frozenReview == nil { print("Owner review pending; fixed deadline \(review.expiry). No command authority yet.") }
                        frozenReview = review
                        // Host review was observed before preparation expiry; never renew this deadline.
                        if Date() >= review.expiry {
                            guard let lease = try? activeLease(bridge, session: session), let candidate = try? bridge.read(GuestEnrollmentActivation.self, name: "activation.json", max: Bridge.maxRequest), candidate.matches(review, lease: lease) else { throw WireError.revoked }
                            activation = candidate
                        }
                    } else if frozenReview != nil { throw WireError.revoked }
                    try await Task.sleep(nanoseconds: 100_000_000)
                }
                guard let activation else { throw WireError.revoked }
                _ = try activeLease(bridge, session: session)
                try bridge.write(GuestEnrollmentReady(activation: activation), name: "ready.json", max: Bridge.maxRequest)
            }
            let cancellation = CancellationFlag()
            signal(SIGINT, SIG_IGN); signal(SIGTERM, SIG_IGN)
            let interrupt = DispatchSource.makeSignalSource(signal: SIGINT, queue: .global()), terminate = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .global())
            interrupt.setEventHandler { cancellation.cancel() }; terminate.setEventHandler { cancellation.cancel() }; interrupt.resume(); terminate.resume()
            defer { interrupt.cancel(); terminate.cancel() }
            // Prompt only after an affirmative guest-local choice. Users may deny either permission.
            if offer == nil {
                let options = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary
                _ = AXIsProcessTrustedWithOptions(options)
                if !CGPreflightScreenCaptureAccess() { _ = CGRequestScreenCaptureAccess() }
            }
            var processed = Set<UUID>()
            print("Active in this guest; Control-C exits. The host can revoke the lease at any time.")
            while !cancellation.isCancelled && (try? activeLease(bridge, session: session)) != nil {
                if let fence = try? bridge.read(GuestConsoleFence.self, name: "owner-fence.json", max: 4096), fence.session == session {
                    let prior = try? bridge.read(GuestConsoleFence.self, name: "owner-fence-ack.json", max: 4096)
                    if prior != fence {
                        if let prior, prior.session == session, prior.instance == fence.instance { bridge.remove("owner-fence-ack.json") }
                        try? bridge.write(fence, name: "owner-fence-ack.json", max: 4096)
                    }
                    try await Task.sleep(nanoseconds: 100_000_000); continue
                }
                let names = try FileManager.default.contentsOfDirectory(atPath: root.path).filter { $0.hasPrefix("request-") && $0.hasSuffix(".json") }.sorted()
                guard processed.count < 4096 else { print("Session request limit reached"); break }
                for name in names.prefix(16) {
                    guard let id = UUID(uuidString: String(name.dropFirst(8).dropLast(5))), !processed.contains(id),
                          let command = try? bridge.read(Command.self, name: name, max: Bridge.maxRequest), command.id == id, command.session == session else { continue }
                    processed.insert(id)
                    let reply: Reply
                    do {
                        try command.validate(); _ = try activeLease(bridge, session: session); guard !fenced(bridge, session: session) else { throw WireError.revoked }
                        if command.operation == .verifiedShutdown {
                            guard execution != nil, let offer, command.target?.lowercased() == offer.instance.uuidString.lowercased() else { throw WireError.revoked }
                            let current = { !cancellation.isCancelled && (try? activeLease(bridge, session: session)) != nil && !fenced(bridge, session: session) && (try? bridge.read(Command.self, name: name, max: Bridge.maxRequest))?.id == id }
                            _ = try await VerifiedShutdown.prepare(current: current)
                            guard current() else { throw WireError.revoked }
                            try VerifiedShutdown.launchFinalizer(root: root, bridge: bridge, offer: offer, command: command)
                            // The detached fixed child waits for this foreground Terminal process to exit before confirmation.
                            try bridge.write(Reply(id: id, ok: true, message: "Guest ordinary shutdown confirmation located"), name: Bridge.replyURL(root, id).lastPathComponent, max: Bridge.maxReply)
                            return
                        } else if command.operation == .run {
                            guard let execution, let request = command.run else { throw WireError.invalid }
                            let process = try GuestProcess.run(request, policy: execution) {
                                !cancellation.isCancelled && (try? activeLease(bridge, session: session)) != nil && !fenced(bridge, session: session) && (try? bridge.read(Command.self, name: name, max: Bridge.maxRequest))?.id == id
                            }
                            reply = Reply(id: id, ok: process.exitCode == 0 && !process.truncated && !process.cancelled && !process.timedOut, message: "Guest-local bounded process", process: process)
                        } else if command.operation == .copy {
                            guard let execution, let request = command.copy else { throw WireError.invalid }
                            var sequence = 0
                            let receipt = GuestCopy(policy: execution, request: request, current: { !cancellation.isCancelled && (try? activeLease(bridge, session: session)) != nil && !fenced(bridge, session: session) && (try? bridge.read(Command.self, name: name, max: Bridge.maxRequest))?.id == id }, progress: { update in
                                guard sequence < 1300 else { return }
                                let progressName = "progress-\(id.uuidString)-\(sequence).json"
                                if (try? bridge.write(update, name: progressName, max: 4096)) != nil { sequence += 1 }
                            }).copy(request, policy: execution)
                            reply = Reply(id: id, ok: receipt.complete, message: receipt.message, copyResult: receipt)
                        } else if command.operation == .logs {
                            guard let execution, execution.allowLogs, let request = command.logRequest else { throw WireError.invalid }
                            let receipt = try GuestLogs.read(request, policy: execution) { !cancellation.isCancelled && (try? activeLease(bridge, session: session)) != nil && !fenced(bridge, session: session) }
                            reply = Reply(id: id, ok: receipt.complete, message: receipt.scope, logs: receipt)
                        } else if command.operation == .sshInfo {
                            guard let user = execution?.sshUser else { throw WireError.invalid }
                            let endpoint = try GuestSSH.endpoint(username: user)
                            reply = Reply(id: id, ok: true, message: "Guest-private address and actual public SSH host key; authentication not yet tested", ssh: endpoint)
                        } else { reply = try await perform(command) }
                    } catch { reply = Reply(id: id, ok: false, message: error.localizedDescription) }
                    guard (try? activeLease(bridge, session: session)) != nil else { break }
                    // A timed-out host request is never resurrected.
                    guard (try? bridge.read(Command.self, name: name, max: Bridge.maxRequest))?.id == id else { continue }
                    try? bridge.write(reply, name: Bridge.replyURL(root, id).lastPathComponent, max: Bridge.maxReply)
                }
                try await Task.sleep(nanoseconds: 50_000_000)
            }
            print("Agent session ended or revoked.")
        } catch { print("Guest helper refused: \(error.localizedDescription)") }
    }
    private static func parsePolicy(_ args: [String]) throws -> GuestExecutionPolicy? {
        if args.isEmpty { return nil }
        var directory: URL?, exchange: URL?, allowed = [String](), index = 0
        var maxMiB = 512, maxEntries = 2048, maxSeconds = 120, allowPull = false, allowLogs = false
        var sshUser: String?
        while index < args.count {
            guard index + 1 < args.count else { throw WireError.invalid }
            let option = args[index], value = args[index + 1]; index += 2
            switch option {
            case "--workdir": guard directory == nil else { throw WireError.invalid }; directory = URL(fileURLWithPath: value, isDirectory: true)
            case "--exchange": guard exchange == nil else { throw WireError.invalid }; exchange = URL(fileURLWithPath: value, isDirectory: true)
            case "--allow-executable": allowed.append(value)
            case "--max-copy-mib": guard let amount = Int(value) else { throw WireError.invalid }; maxMiB = amount
            case "--max-copy-files": guard let amount = Int(value) else { throw WireError.invalid }; maxEntries = amount
            case "--max-copy-seconds": guard let amount = Int(value) else { throw WireError.invalid }; maxSeconds = amount
            case "--allow-pull": guard value == "yes" else { throw WireError.invalid }; allowPull = true
            case "--allow-logs": guard value == "yes" else { throw WireError.invalid }; allowLogs = true
            case "--ssh-user": guard sshUser == nil else { throw WireError.invalid }; sshUser = value
            default: throw WireError.invalid
            }
        }
        guard let directory else { throw WireError.invalid }
        return try GuestExecutionPolicy(directory: directory, executables: allowed, exchange: exchange, maxCopyMiB: maxMiB, maxCopyEntries: maxEntries, maxCopySeconds: maxSeconds, allowPull: allowPull, allowLogs: allowLogs, sshUser: sshUser)
    }
    private static func isVirtualized() -> Bool {
        var present: Int32 = 0, length = MemoryLayout<Int32>.size
        return sysctlbyname("kern.hv_vmm_present", &present, &length, nil, 0) == 0 && present == 1
    }
    private static func fenced(_ bridge: BridgeDirectory, session: UUID) -> Bool {
        (try? bridge.read(GuestConsoleFence.self, name: "owner-fence.json", max: 4096))?.session == session
    }
    private static func activeLease(_ bridge: BridgeDirectory, session: UUID) throws -> Lease {
        let lease = try bridge.read(Lease.self, name: "lease.json", max: Bridge.maxRequest)
        guard lease.session == session, lease.expiry > Date(), lease.expiry.timeIntervalSinceNow <= 30 * 60 else { throw WireError.revoked }
        return lease
    }
    @MainActor private static func perform(_ command: Command) async throws -> Reply {
        let id = command.id
        switch command.operation {
        case .configure, .create, .start, .stop, .share, .authorizeGuest, .run, .copy, .snapshot, .list, .stopAll, .forceStopAll, .select, .restart, .pause, .resume, .logs, .sshInfo, .expose, .verifiedShutdown:
            throw WireError.invalid
        case .telemetry:
            return Reply(id: id, ok: true, message: "Guest-local system and process telemetry", telemetry: GuestTelemetry.sample())
        case .status:
            return Reply(id: id, ok: true, message: "Guest-local helper; Accessibility \(AXIsProcessTrusted() ? "granted" : "not granted"), Screen Recording \(CGPreflightScreenCaptureAccess() ? "granted" : "not granted")")
        case .screenshot:
            guard CGPreflightScreenCaptureAccess() else { return Reply(id: id, ok: false, message: "Guest Screen Recording permission is not granted") }
            let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
            guard let display = content.displays.first(where: { $0.displayID == CGMainDisplayID() }) else { throw WireError.invalid }
            let config = SCStreamConfiguration(); let scale = min(1.0, 1920.0 / Double(max(display.width, display.height)))
            config.width = Int(Double(display.width) * scale); config.height = Int(Double(display.height) * scale); config.showsCursor = true
            let image = try await SCScreenshotManager.captureImage(contentFilter: SCContentFilter(display: display, excludingWindows: []), configuration: config)
            guard let png = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]), png.count <= 10 * 1024 * 1024 else { throw WireError.tooLarge }
            return Reply(id: id, ok: true, message: "Guest main display screenshot; normalized coordinates are relative to this display", png: png)
        case .clipboardRead:
            let text = NSPasteboard.general.string(forType: .string) ?? ""
            guard text.utf8.count <= 4_096 else { throw WireError.tooLarge }
            return Reply(id: id, ok: true, message: "Guest clipboard only", text: text)
        case .clipboardWrite:
            NSPasteboard.general.clearContents(); guard NSPasteboard.general.setString(command.text ?? "", forType: .string) else { throw WireError.io }
        case .scroll:
            guard AXIsProcessTrusted(), let x = command.x, let y = command.y else { return Reply(id: id, ok: false, message: "Guest Accessibility permission is not granted") }
            guard let event = CGEvent(scrollWheelEvent2Source: nil, units: .pixel, wheelCount: 2, wheel1: Int32(y.rounded()), wheel2: Int32(x.rounded()), wheel3: 0) else { throw WireError.io }
            event.post(tap: .cghidEventTap)
        case .click, .rightClick, .doubleClick, .move:
            guard AXIsProcessTrusted(), let x = command.x, let y = command.y else { return Reply(id: id, ok: false, message: "Guest Accessibility permission is not granted") }
            let bounds = CGDisplayBounds(CGMainDisplayID())
            let point = CGPoint(x: bounds.minX + min(x * bounds.width, bounds.width - 1), y: bounds.minY + min(y * bounds.height, bounds.height - 1))
            let right = command.operation == .rightClick, button: CGMouseButton = right ? .right : .left
            if command.operation == .move {
                guard let event = CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: point, mouseButton: button) else { throw WireError.io }
                event.post(tap: .cghidEventTap)
            } else {
                let count = command.operation == .doubleClick ? 2 : 1
                for index in 1...count {
                    guard let down = CGEvent(mouseEventSource: nil, mouseType: right ? .rightMouseDown : .leftMouseDown, mouseCursorPosition: point, mouseButton: button),
                          let up = CGEvent(mouseEventSource: nil, mouseType: right ? .rightMouseUp : .leftMouseUp, mouseCursorPosition: point, mouseButton: button) else { throw WireError.io }
                    down.setIntegerValueField(.mouseEventClickState, value: Int64(index)); up.setIntegerValueField(.mouseEventClickState, value: Int64(index))
                    down.post(tap: .cghidEventTap); up.post(tap: .cghidEventTap)
                }
            }
        case .key, .text:
            guard AXIsProcessTrusted() else { return Reply(id: id, ok: false, message: "Guest Accessibility permission is not granted") }
            let code = CGKeyCode(command.key ?? 0)
            guard let down = CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: true), let up = CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: false) else { throw WireError.io }
            var flags: CGEventFlags = []
            for modifier in command.modifiers ?? [] {
                switch modifier { case .command: flags.insert(.maskCommand); case .shift: flags.insert(.maskShift); case .control: flags.insert(.maskControl); case .option: flags.insert(.maskAlternate) }
            }
            down.flags = flags; up.flags = flags
            if command.operation == .text {
                let units = Array((command.text ?? "").utf16)
                guard !units.isEmpty else { return Reply(id: id, ok: true, message: "Empty text; no event posted") }
                units.withUnsafeBufferPointer { ptr in
                    down.keyboardSetUnicodeString(stringLength: ptr.count, unicodeString: ptr.baseAddress)
                    up.keyboardSetUnicodeString(stringLength: ptr.count, unicodeString: ptr.baseAddress)
                }
            }
            down.post(tap: .cghidEventTap); up.post(tap: .cghidEventTap)
        }
        return Reply(id: id, ok: true, message: "Guest operation submitted; application behavior is not guaranteed")
    }
}

private final class CancellationFlag: @unchecked Sendable {
    private let lock = NSLock()
    private var cancelled = false
    var isCancelled: Bool { lock.lock(); defer { lock.unlock() }; return cancelled }
    func cancel() { lock.lock(); cancelled = true; lock.unlock() }
}
