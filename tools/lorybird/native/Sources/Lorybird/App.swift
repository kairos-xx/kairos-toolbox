import AppKit
import Combine
import Foundation
import Virtualization
import LorybirdProtocol

/// The menu-bar app owns the VM independent of window visibility.
/// Visible user windows participate in the Dock and app switcher; headless operation remains accessory-only.
@MainActor private final class MenuApplication: NSObject, NSApplicationDelegate, NSMenuDelegate, NSWindowDelegate {
    private let controller = VMController()
    private let statusItem = NSStatusBar.system.statusItem(withLength: 40)
    private let menu = NSMenu()
    private var actions: [Int: () -> Void] = [:]
    private var observer: AnyCancellable?
    private var console: NSWindow?
    private var setupWindow: NSWindow?
    private var setupStatus: NSTextField?
    private var setupIPSWButton: NSButton?
    private var setupAuthorizationButton: NSButton?
    private var setupConsoleButton: NSButton?
    private var modalPresentationDepth = 0
    private var pendingOwnerPrompt: String?
    private var ownerInput = false
    private var activatingHandoff = false
    private var autoPresentedGuestReview: UUID?
    private var guestOperation = false
    private var nextAction = 0
    private var monitorTimer: Timer?
    private var monitorRows = [NSMenuItem]()
    private var monitorOpen = false
    private var monitorGeneration = UUID()
    private var telemetryInFlight = false
    private var latestGuest: GuestMetrics?
    private var priorGuest: GuestMetrics?
    private var sampledInstance: UUID?
    private var sampledSession: UUID?
    private var lastHost: (Double, Double)?
    private var hostCPU: Double?
    private let appBorn = ProcessInfo.processInfo.systemUptime
    private var sampleTicks = 0

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)
        if let iconURL = Bundle.main.url(forResource: "Lorybird", withExtension: "icns"), let icon = NSImage(contentsOf: iconURL) {
            NSApp.applicationIconImage = icon
        }
        menu.autoenablesItems = false
        menu.delegate = self
        menu.addItem(NSMenuItem(title: "Lorybird", action: nil, keyEquivalent: ""))
        statusItem.autosaveName = "Lorybird.Management"
        statusItem.isVisible = true
        statusItem.menu = menu
        observer = controller.objectWillChange.sink { [weak self] _ in
            Task { @MainActor in self?.refreshIndicator() }
        }
        controller.restoreRememberedOwnerControls()
        refreshIndicator()
        // Normal installed startup stays accessory-only; explicit reopen/menu still shows Setup.
        if !controller.installed { showSetup() }
    }
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        showSetup(); return true
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
    func applicationDidHide(_ notification: Notification) { refreshActivationPolicy() }
    func applicationDidUnhide(_ notification: Notification) { refreshActivationPolicy() }
    private func showInDock() {
        if NSApp.activationPolicy() != .regular { NSApp.setActivationPolicy(.regular) }
    }
    private func refreshActivationPolicy(excluding closing: NSWindow? = nil) {
        let visible = [setupWindow, console].compactMap { $0 }.filter { $0 !== closing && $0.isVisible && !$0.isMiniaturized }.count
        let policy: NSApplication.ActivationPolicy = WindowPresentation.regular(visibleWindows: visible, modalDepth: modalPresentationDepth, hidden: NSApp.isHidden) ? .regular : .accessory
        if NSApp.activationPolicy() != policy { NSApp.setActivationPolicy(policy) }
    }
    private func withModalPresentation<T>(_ action: () -> T) -> T {
        modalPresentationDepth += 1; showInDock(); NSApp.activate(ignoringOtherApps: true)
        defer { modalPresentationDepth -= 1; refreshActivationPolicy() }
        return action()
    }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if controller.busy || controller.vm?.state == .running || controller.vm?.state == .paused || controller.vm?.state == .stopping {
            inform("Lorybird still owns a guest", "Stop the guest before quitting. Closing its console keeps it running.")
            return .terminateCancel
        }
        controller.revokeManagement(); controller.revokeAgent()
        return .terminateNow
    }
    private func refreshIndicator() {
        let state = MenuVMState.resolve(phase: controller.phase, running: controller.running, busy: controller.busy || controller.pendingShare != nil || controller.pendingForceStop || controller.pendingForward != nil, paused: controller.vm?.state == .paused)
        let symbol = NSImage(systemSymbolName: "macwindow", accessibilityDescription: "Lorybird")
        let mark = Bundle.main.url(forResource: "LorybirdMenu", withExtension: "png").flatMap { NSImage(contentsOf: $0) }
        mark?.size = NSSize(width: 18, height: 18)
        let icon = mark ?? symbol?.withSymbolConfiguration(.init(pointSize: 14, weight: .medium)) ?? NSImage(named: NSImage.computerName)
        icon?.isTemplate = true
        statusItem.button?.image = icon
        statusItem.button?.imagePosition = .imageLeft
        statusItem.button?.imageScaling = .scaleProportionallyDown
        // Attributed foreground is paired with textual state and accessibility label.
        let title = NSMutableAttributedString(string: icon == nil ? "LB" : "")
        let color: NSColor = state == .running ? .systemGreen : state == .working || state == .paused ? .systemOrange : state == .failed ? .systemRed : .secondaryLabelColor
        title.append(NSAttributedString(string: " ●", attributes: [.foregroundColor: color]))
        statusItem.button?.attributedTitle = title
        statusItem.button?.toolTip = "Lorybird · \(state.rawValue) · \(controller.phase)"
        statusItem.button?.setAccessibilityLabel("Lorybird, \(state.rawValue), \(controller.phase)")
        refreshSetup()
        if controller.pendingEnrollment == nil { autoPresentedGuestReview = nil }
        if controller.pendingGuestReviewReady, ownerInput, !guestOperation, !telemetryInFlight, pendingOwnerPrompt == nil, modalPresentationDepth == 0,
           let session = controller.pendingEnrollment, autoPresentedGuestReview != session.id,
           (try? controller.guestEnrollmentAcceptance()) != nil {
            autoPresentedGuestReview = session.id; reviewGuestHandoff()
        }
        if let console, !controller.running && controller.vm?.state != .paused {
            console.close()
        }
    }
    private var shortID: String? { controller.instanceID.map { String($0.uuidString.prefix(8)).lowercased() } }
    private var activeGuest: Bool { controller.activeAgent != nil && controller.running && !ownerInput && !guestOperation }
    private func item(_ title: String, in target: NSMenu, enabled: Bool = true, symbol: String? = nil, key: String = "", perform: (() -> Void)? = nil) -> NSMenuItem {
        let result = NSMenuItem(title: title, action: perform == nil ? nil : #selector(performMenuAction(_:)), keyEquivalent: key)
        result.target = self
        if let symbol { result.image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil) }
        result.isEnabled = enabled && perform != nil
        if let perform { nextAction += 1; result.tag = nextAction; actions[nextAction] = perform }
        target.addItem(result); return result
    }
    @objc private func performMenuAction(_ sender: NSMenuItem) { guard modalPresentationDepth == 0, pendingOwnerPrompt == nil else { return }; actions[sender.tag]?() }
    private func heading(_ title: String, in target: NSMenu) { _ = item(title, in: target, enabled: false) }
    private func submenu(_ title: String) -> NSMenu {
        let child = NSMenu(title: title); child.autoenablesItems = false
        let parent = NSMenuItem(title: title, action: nil, keyEquivalent: ""); parent.submenu = child; parent.isEnabled = true; menu.addItem(parent)
        return child
    }
    func menuWillOpen(_ menu: NSMenu) {
        guard menu === self.menu else { return }
        actions.removeAll(); nextAction = 0; menu.removeAllItems(); monitorRows.removeAll()
        monitorOpen = true; monitorGeneration = UUID(); sampleTicks = 0
        heading("LORYBIRD  ·  \(controller.phase)", in: menu)
        _ = item("Open setup…", in: menu, symbol: "gearshape") { self.showSetup() }
        if let progress = controller.installerProgress { heading("Installing · \(Int(progress.fractionCompleted * 100))%", in: menu) }
        if let shortID { heading("\(shortID) · \(controller.settings.cpu) vCPU · \(controller.settings.memoryGiB) GiB", in: menu) }
        heading(ownerInput ? "Input: owner console" : controller.activeAgent == nil ? "Input: not authorized" : "Input: delegated guest session", in: menu)
        if let error = controller.error { _ = item("Show latest error…", in: menu, symbol: "exclamationmark.triangle") { self.inform("Lorybird error", error) } }
        for _ in 0..<8 { monitorRows.append(item("—", in: menu, enabled: false)) }
        // Paint cached/host rows first; a telemetry request must not disable every guest action during menu construction.
        updateMonitor(allowGuestSample: false)
        monitorTimer?.invalidate()
        let timer = Timer(timeInterval: 3, repeats: true) { [weak self] _ in Task { @MainActor in self?.updateMonitor() } }
        RunLoop.main.add(timer, forMode: .common); RunLoop.main.add(timer, forMode: .eventTracking); monitorTimer = timer
        menu.addItem(.separator())
        let instances = submenu("Virtual machines")
        _ = item("Prepare new blank VM0…", in: instances, enabled: controller.ownerCanEdit, symbol: "plus") {
            if self.confirm("Prepare a fresh VM0?", "Creates a new instance selection. Existing disks and snapshots are preserved; installation and first boot are separate.") { self.attempt { try self.controller.ownerPrepareBlank() }; self.showSetup() }
        }
        do {
            let rows = try controller.ownerInstances()
            if rows.isEmpty { heading("No registered VM", in: instances) }
            for row in rows {
                let active = row.selected && controller.running
                let prefix = active ? "🟢" : row.selected && controller.busy ? "🟠" : row.selected && controller.vm?.state == .paused ? "🟡" : "⚪️"
                let entry = item("\(prefix) \(row.shortID) · \(row.state) · \(row.cpu)vCPU/\(row.memoryGiB)GiB", in: instances, enabled: !row.selected && controller.ownerCanEdit) { self.attempt { try self.controller.ownerSelect(row.id) } }
                entry.state = row.selected ? .on : .off
            }
        } catch { heading("Registry unavailable · \(error.localizedDescription)", in: instances) }
        _ = item("Configure selected VM…", in: menu, enabled: controller.ownerCanEdit, symbol: "slider.horizontal.3") { self.configure() }
        _ = item("Choose local IPSW…", in: menu, enabled: !controller.installed && controller.ownerCanEdit, symbol: "doc.badge.plus") { self.chooseIPSW() }
        _ = item("Install macOS…", in: menu, enabled: !controller.installed && controller.ownerCanEdit && controller.restoreImage != nil, symbol: "arrow.down.to.line") {
            if self.confirm("Install macOS from selected IPSW?", "Creates a new disk; no download or overwrite.") { Task { await self.controller.install() } }
        }
        menu.addItem(.separator())
        _ = item("Start", in: menu, enabled: controller.canStart, symbol: "play.fill") { Task { await self.controller.start() } }
        _ = item("Pause", in: menu, enabled: !controller.busy && controller.vm?.canPause == true, symbol: "pause.fill") { self.releaseConsole(); Task { await self.controller.pause() } }
        _ = item("Resume", in: menu, enabled: !controller.busy && controller.vm?.canResume == true, symbol: "play.circle") { Task { await self.controller.resume() } }
        _ = item("Restart", in: menu, enabled: !controller.busy && controller.vm?.canRequestStop == true, symbol: "arrow.clockwise") {
            if self.confirm("Restart selected guest?", "Requests graceful shutdown, then restarts only the same owned VM.") { self.releaseConsole(); self.controller.ownerRequestRestart() }
        }
        _ = item("Shut down", in: menu, enabled: !controller.busy && controller.vm?.canRequestStop == true, symbol: "power") { self.releaseConsole(); self.controller.shutdown() }
        _ = item(console == nil ? "Show console · leave headless mode" : "Hide console · run headless", in: menu, enabled: controller.running || controller.vm?.state == .paused, symbol: "display") {
            if self.console == nil { self.takeControl() } else { self.requestConsoleRelease() }
        }
        _ = item(ownerInput ? "Release owner keyboard and mouse" : "Take control · keyboard and mouse", in: menu, enabled: controller.running || ownerInput, symbol: "cursorarrow.rays") {
            if self.ownerInput { self.requestConsoleRelease() } else { self.takeControl() }
        }
        _ = item("Stop all owned guests", in: menu, enabled: controller.running || controller.vm?.state == .paused, symbol: "stop.circle") {
            self.releaseConsole()
            Task { if self.controller.vm?.state == .paused { await self.controller.resume() }; self.controller.shutdown() }
        }
        _ = item("Force stop…", in: menu, enabled: !controller.busy && controller.vm?.canStop == true, symbol: "exclamationmark.octagon") {
            self.requestForceStop(pending: false)
        }
        menu.addItem(.separator())
        let files = submenu("Files and live shares")
        _ = item("Choose Exchange folder…", in: files, enabled: controller.ownerCanEdit) { self.withModalPresentation { self.controller.chooseExchange() } }
        _ = item("Detach Exchange folder", in: files, enabled: controller.ownerCanEdit && controller.exchangePath != nil) { self.attempt { try self.controller.ownerDetachExchange() } }
        _ = item("Exchange read/write", in: files, enabled: controller.ownerCanEdit && controller.exchangePath != nil) { 
            var value = self.controller.settings; value.shareWritable.toggle(); self.attempt { try self.controller.ownerConfigure(value) }
        }.state = controller.settings.shareWritable ? .on : .off
        _ = item("Reveal Exchange", in: files, enabled: controller.exchangePath != nil) { self.controller.revealExchange() }
        _ = item("Import file to Exchange…", in: files, enabled: controller.exchangePath != nil) { self.withModalPresentation { self.controller.importFile() } }
        _ = item("Export file from Exchange…", in: files, enabled: controller.exchangePath != nil) { self.withModalPresentation { self.controller.exportFile() } }
        _ = item("Push Exchange → guest…", in: files, enabled: activeGuest) { self.copyGuest(direction: "push") }
        _ = item("Pull guest → Exchange…", in: files, enabled: activeGuest && controller.settings.shareWritable) { self.copyGuest(direction: "pull") }
        _ = item("Clipboard Sharing", in: files, enabled: controller.clipboardSession != nil || (ownerInput && controller.running)) { self.toggleClipboardSharing() }.state = controller.clipboardSharing ? .on : .off
        if controller.clipboardSession != nil && !controller.clipboardSharing { heading("Clipboard Sharing · awaiting guest consent or peer", in: files) }
        else if let failure = controller.clipboardFailure, failure.instance == controller.instanceID { heading("Clipboard Sharing · OFF · \(failure.message)", in: files) }
        _ = item("Add named live share…", in: files, enabled: controller.ownerCanEdit) { self.addShare() }
        for share in controller.sharedFolders() {
            heading("\(share.name) · \(share.writable ? "RW" : "RO")", in: files)
            if share.name != "Exchange" { _ = item("Remove \(share.name)…", in: files, enabled: controller.ownerCanEdit) { if self.confirm("Remove live share?", share.name) { self.attempt { try self.controller.ownerRemoveShare(share.name) } } } }
        }
        let snapshots = submenu("Snapshots and golden bases")
        _ = item("Capture clean OS VM0…", in: snapshots, enabled: controller.canCaptureOSSeed) {
            if self.confirm("Capture immutable VM0?", "An unbooted, unshared macOS installation is captured offline and verified. The VM0 source remains protected from boot.") { self.attempt { try self.controller.ownerSnapshot(SnapshotRequest(action: "captureOSSeed", name: "VM0")) } }
        }
        _ = item("Create offline snapshot…", in: snapshots, enabled: controller.installed && !controller.isOSSeed && controller.ownerCanEdit) { self.capture(base: false) }
        if let verified = controller.verifiedBaseProfile { heading("Verified profile · \(verified)", in: snapshots) }
        _ = item("Prepare sanitized golden base…", in: snapshots, enabled: controller.installed && controller.ownerCanEdit && controller.baseProvisionCurrent) { self.capture(base: true) }
        do {
            for snapshot in try controller.ownerSnapshots() {
                _ = item("\(snapshot.kind) · \(snapshot.name) · \(snapshot.id.uuidString.prefix(8))", in: snapshots, enabled: controller.ownerCanEdit) {
                    if self.confirm("Restore as new VM?", "The existing VM is kept. \(snapshot.name). Base forks have new machine identities and require their own credential setup.") { self.attempt { try self.controller.ownerSnapshot(SnapshotRequest(action: snapshot.kind == "os-base" ? "cloneOSSeed" : snapshot.kind == "base" ? "cloneBase" : "restore", id: snapshot.id)) } }
                }
                if snapshot.kind == "base" { _ = item("Launch a fresh clone of \(snapshot.name)…", in: snapshots, enabled: controller.ownerCanEdit) {
                    if self.confirm("Launch new base clone?", "New VM identity; rotate credentials before agent authorization.") { self.attempt { try self.controller.ownerSnapshot(SnapshotRequest(action: "launchBase", id: snapshot.id)) } }
                } }
            }
        } catch { heading("Snapshots unavailable", in: snapshots) }
        let routes = submenu("Guest web addresses")
        if !controller.routeStatus.isEmpty { heading(controller.routeStatus, in: routes) }
        _ = item("Expose guest port…", in: routes, enabled: activeGuest && !telemetryInFlight) { self.exposeRoute(port: nil, pending: false) }
        for route in controller.exposedRoutes {
            _ = item("Open \(route.url)", in: routes) { if let url = URL(string: route.url) { NSWorkspace.shared.open(url) } }
            _ = item("Revoke \(route.mode) · port \(route.guestPort)", in: routes) { self.controller.ownerRevokeRoute(route.guestPort) }
        }
        if let requested = controller.pendingForward {
            _ = item("Review requested port \(requested)…", in: routes) { self.exposeRoute(port: requested, pending: true) }
            _ = item("Decline requested route", in: routes) { self.controller.ownerRejectForward() }
        }
        let provisioning = submenu("Provision agent-ready base")
        _ = item("Verify developer tools & shut down for golden base…", in: provisioning, enabled: activeGuest && controller.activeAgent?.canSealForVerifiedShutdown == true) {
            guard self.activeGuest, let id = self.controller.instanceID else { return }
            self.requestOwnerConfirmation("Verify and shut down exact developer VM?", "VM \(id.uuidString.prefix(8).lowercased()) · seals all other guest commands, runs the fixed signed verification, then requests only ordinary guest shutdown. No force. A base receipt is admitted only after the same guest actually stops.") { [weak self] in
                guard let self, self.activeGuest, self.controller.instanceID == id else { return }
                self.guestOperation = true
                Task {
                    defer { self.guestOperation = false }
                    do {
                        let deadline = Date().addingTimeInterval(15)
                        while self.telemetryInFlight, Date() < deadline { try await Task.sleep(nanoseconds: 100_000_000) }
                        guard !self.telemetryInFlight else { throw WireError.timeout }
                        self.inform("Developer VM verified and stopped", try await self.controller.ownerVerifyAndShutdownDeveloperBase())
                    } catch { self.inform("Verified shutdown unavailable", error.localizedDescription) }
                }
            }
        }
        _ = item("Developer tools · verify", in: provisioning, enabled: activeGuest) {
            guard self.activeGuest else { return }
            self.guestOperation = true
            Task {
                defer { self.guestOperation = false }
                do {
                    let deadline = Date().addingTimeInterval(15)
                    while self.telemetryInFlight, Date() < deadline { try await Task.sleep(nanoseconds: 100_000_000) }
                    guard !self.telemetryInFlight else { throw WireError.timeout }
                    self.inform("Verified developer tools", try await self.controller.ownerVerifyDeveloperTools())
                }
                catch { self.inform("Developer verification unavailable", error.localizedDescription) }
            }
        }
        for profile in ["minimal", "dev", "browser"] {
            for operation in ["plan", "apply", "verify"] {
                _ = item("\(profile.capitalized) · \(operation)", in: provisioning, enabled: activeGuest && !telemetryInFlight) {
                    if operation == "apply", !self.confirm("Apply offline \(profile) profile?", "Uses only the guest-local pinned cache. Large jobs may exceed the guest lease timeout; manual guest invocation is then required.") { return }
                    self.guestOperation = true
                    Task {
                        defer { self.guestOperation = false }
                        do { self.inform("Provision \(profile) · \(operation)", try await self.controller.ownerProvision(profile: profile, operation: operation)) }
                        catch { self.inform("Provisioning unavailable", error.localizedDescription) }
                    }
                }
            }
        }
        let inspect = submenu("Resources, logs and capture")
        _ = item("Host resources…", in: inspect) { self.showJSON(self.controller.ownerHostState(), title: "Host app and configured resources") }
        _ = item("Guest resources & processes…", in: inspect, enabled: activeGuest) { self.guest(.telemetry, title: "Guest resources") }
        _ = item("Host lifecycle log…", in: inspect) { self.inform("Lorybird lifecycle", self.controller.ownerLifecycle().joined(separator: "\n")) }
        _ = item("Guest system log (metadata)…", in: inspect, enabled: activeGuest) { self.guest(.logs, title: "Guest unified log", logs: LogRequest(minutes: 5, limit: 50, includeMessage: false)) }
        _ = item("Save guest screenshot…", in: inspect, enabled: activeGuest) { self.guest(.screenshot, title: "Guest screenshot") }
        _ = item("Copy interactive guest shell command", in: inspect, enabled: activeGuest && shortID != nil) { if let id = self.shortID { self.copyText("lorybird \(id) shell") } }
        let access = submenu("Agent permissions")
        _ = item("Authorize CLI management…", in: access, enabled: controller.managementAgent == nil && !ownerInput) {
            self.requestManagementAuthorization()
        }
        _ = item("Remember local owner controls for this VM…", in: access, enabled: controller.installed && !controller.autoConsoleAllowed()) {
            guard let id = self.controller.instanceID else { return }
            self.requestOwnerConfirmation("Remember local lifecycle and automatic console control?", "VM \(id.uuidString.prefix(8).lowercased()) only · local current macOS user and exact signed app. Fresh short-lived lifecycle credentials; list/status/start/graceful stop/offline ordinary snapshots. No force, create, network/share, guest permissions or host execution. Opening console fences existing guest input; release resumes only the same unexpired scope. Revoke at any time.") { [weak self] in
                guard let self, self.controller.instanceID == id else { return }; self.attempt { try self.controller.rememberOwnerControls(instance: id) }
            }
        }.state = controller.autoConsoleAllowed() ? .on : .off
        _ = item("Forget all remembered owner controls", in: access, enabled: controller.rememberedOwnerPolicy != nil) { self.attempt { try self.controller.forgetOwnerControls() } }
        _ = item("Revoke management & guest", in: access, enabled: controller.managementAgent != nil || controller.activeAgent != nil) { self.controller.revokeManagement() }
        _ = item("Authorize selected guest…", in: access, enabled: controller.running && !ownerInput && controller.activeAgent == nil && !controller.needsProvisioning) {
            guard let id = self.controller.instanceID else { return }
            self.requestOwnerConfirmation("Authorize local guest session?", "30 minutes. The helper requires separate guest consent. No host input.") { [weak self] in
                guard let self, self.controller.instanceID == id, self.controller.running, !self.ownerInput, !self.controller.needsProvisioning else { return }
                self.controller.allowAgent()
            }
        }
        _ = item("Prepare guest handoff…", in: access, enabled: ownerInput && controller.running && !controller.needsProvisioning && controller.pendingEnrollment == nil) {
            guard let id = self.controller.instanceID else { return }
            self.requestOwnerConfirmation("Prepare guest handoff?", "VM \(id.uuidString.prefix(8).lowercased()) · no active agent access yet. Preparation: up to 15 minutes. A valid guest receipt first observed before preparation expires gets a separate fixed owner review window of up to 5 minutes. No renewal or automatic approval. Run the guest helper and approve its exact scope.") { [weak self] in
                guard let self, self.ownerInput, self.controller.instanceID == id else { return }
                self.attempt { try self.controller.prepareGuestEnrollment() }
            }
        }
        if let offer = controller.pendingEnrollment?.enrollmentOffer {
            let accepted = (try? controller.guestEnrollmentAcceptance()) != nil
            let expiry = DateFormatter.localizedString(from: controller.pendingEnrollment?.enrollmentReviewDeadline ?? offer.expiry, dateStyle: .none, timeStyle: .medium)
            heading(accepted ? "Guest accepted · review by \(expiry)" : "Awaiting guest consent · expires \(expiry)", in: access)
            _ = item("Review guest consent and release console…", in: access, enabled: ownerInput && accepted) { self.reviewGuestHandoff() }
            _ = item("Cancel pending guest handoff", in: access) { self.controller.cancelGuestEnrollment() }
        }
        _ = item("Revoke guest session", in: access, enabled: controller.activeAgent != nil) { self.controller.revokeAgent() }
        if let session = controller.managementAgent { _ = item("Copy management connection path", in: access) { self.copyText(session.descriptor.path) } }
        if let session = controller.activeAgent { _ = item("Copy guest connection path", in: access) { self.copyText(session.descriptor.path) } }
        if controller.needsProvisioning { _ = item("Attest rotated clone credentials…", in: access, enabled: controller.running) {
            guard let id = self.controller.instanceID else { return }
            self.requestOwnerConfirmation("Credentials and host keys rotated?", "Only attest after actual guest provisioning.") { [weak self] in
                guard let self, self.controller.instanceID == id else { return }; self.controller.attestNewInstanceCredentials()
            }
        } }
        if let pending = controller.pendingShare {
            menu.addItem(.separator()); heading("OWNER ACTION · Share \(pending.name)", in: menu)
            _ = item("Review and approve share…", in: menu) { if self.confirm("Share \(pending.name)?", "\(pending.path) · \(pending.writable ? "RW" : "RO")") { self.controller.approveShare() } }
            _ = item("Decline share", in: menu) { self.controller.rejectShare() }
        }
        if controller.pendingForceStop {
            _ = item("Review requested force-stop…", in: menu) { self.requestForceStop(pending: true) }
            _ = item("Decline force-stop", in: menu) { self.controller.declineForceStopAll() }
        }
        menu.addItem(.separator())
        _ = item("Copy Agent Instructions", in: menu) {
            guard let url = Bundle.main.url(forResource: "AgentInstructions", withExtension: "md"), let text = try? String(contentsOf: url, encoding: .utf8), !text.isEmpty else { self.inform("Instructions unavailable", "The bundled agent guide is missing."); return }
            self.copyText(text)
        }
        _ = item("Quit Lorybird", in: menu, key: "q") { NSApp.terminate(nil) }
    }
    func menuDidClose(_ menu: NSMenu) {
        guard menu === self.menu else { return }
        monitorOpen = false; monitorGeneration = UUID(); monitorTimer?.invalidate(); monitorTimer = nil
        monitorRows.removeAll(); priorGuest = nil; latestGuest = nil; lastHost = nil; hostCPU = nil
    }
    private func setMonitor(_ index: Int, label: String, detail: String, ratio: Double? = nil) {
        guard monitorRows.indices.contains(index) else { return }
        let row = monitorRows[index]
        let title = NSMutableAttributedString(string: label + "  ", attributes: [.font: NSFont.systemFont(ofSize: 11, weight: .semibold), .foregroundColor: NSColor.secondaryLabelColor])
        if let ratio, ratio.isFinite, (0...1).contains(ratio) {
            let filled = Int((ratio * 8).rounded()), tint: NSColor = ratio >= 0.9 ? .systemRed : ratio >= 0.75 ? .systemOrange : .systemGreen
            title.append(NSAttributedString(string: String(repeating: "▰", count: filled), attributes: [.font: NSFont.monospacedSystemFont(ofSize: 10, weight: .medium), .foregroundColor: tint]))
            title.append(NSAttributedString(string: String(repeating: "▱", count: 8 - filled) + "  ", attributes: [.font: NSFont.monospacedSystemFont(ofSize: 10, weight: .medium), .foregroundColor: NSColor.tertiaryLabelColor]))
        }
        title.append(NSAttributedString(string: detail, attributes: [.font: NSFont.monospacedDigitSystemFont(ofSize: 11, weight: .regular), .foregroundColor: NSColor.labelColor]))
        row.title = label + " · " + detail; row.attributedTitle = title
        row.toolTip = row.title
    }
    private func gib(_ bytes: UInt64) -> String { String(format: "%.1f GiB", Double(bytes) / 1_073_741_824) }
    private func elapsed(_ seconds: Double) -> String {
        guard seconds.isFinite, seconds >= 0, seconds < Double(Int.max / 2) else { return "unknown" }
        let minutes = Int(seconds) / 60
        return "\(minutes / 60)h \(minutes % 60)m"
    }
    private func updateMonitor(allowGuestSample: Bool = true) {
        guard monitorOpen else { return }
        sampleTicks += 1
        let now = ProcessInfo.processInfo.systemUptime, state = controller.ownerHostState()
        if let metrics = state.metrics {
            if let user = metrics.appUserCPUSeconds, let system = metrics.appSystemCPUSeconds {
                let total = user + system
                if let previous = lastHost, now > previous.0, total >= previous.1 { hostCPU = (total - previous.1) / (now - previous.0) }
                lastHost = (now, total)
            }
            setMonitor(0, label: "HOST APP", detail: "uptime " + elapsed(now - appBorn) + (hostCPU.map { String(format: " · CPU %.1f%% core", $0 * 100) } ?? " · CPU sampling"))
            setMonitor(1, label: "Host RAM", detail: metrics.appPeakRSSBytes.map { "peak " + gib($0) } ?? "unknown")
            let disk = metrics.diskAllocatedBytes.flatMap { value in value >= 0 ? gib(UInt64(value)) : nil }
            let logical = metrics.diskLogicalBytes.flatMap { value in value >= 0 ? gib(UInt64(value)) : nil }
            setMonitor(2, label: "VM image", detail: disk.map { "\($0) allocated / \(logical ?? "unknown") logical" } ?? "unknown")
        }
        let session = controller.activeAgent
        if sampledInstance != controller.instanceID || sampledSession != session?.id {
            sampledInstance = controller.instanceID; sampledSession = session?.id; latestGuest = nil; priorGuest = nil
        }
        if let sample = latestGuest, let session, session.expiry > Date(), controller.running, !ownerInput {
            let age = Date().timeIntervalSince(sample.sampledAt)
            let fresh = age >= -2 && age <= 15
            setMonitor(3, label: "GUEST OS", detail: fresh ? "uptime " + (sample.uptimeSeconds.map(elapsed) ?? "unknown") + String(format: " · %.0fs old", max(0, age)) : "stale · last sample withheld")
            if fresh {
                let ratio = priorGuest.flatMap { MenuUtilization.cpu(previous: $0.cpuTicks, current: sample.cpuTicks) }
                setMonitor(4, label: "Guest CPU", detail: ratio.map { String(format: "%.0f%%", $0 * 100) } ?? "sampling", ratio: ratio)
                let active = sample.activeMemoryBytes.flatMap { MenuUtilization.fraction(used: $0, total: sample.physicalMemoryBytes) }
                let free = sample.freeMemoryBytes.map(gib) ?? "unknown"
                setMonitor(5, label: "Guest RAM", detail: sample.activeMemoryBytes.map { "\(gib($0)) active · \(free) free" } ?? "unknown", ratio: active)
                let disk = MenuUtilization.disk(capacity: sample.guestRootCapacityBytes, available: sample.guestRootAvailableBytes)
                setMonitor(6, label: "Guest disk", detail: sample.guestRootAvailableBytes.flatMap { $0 >= 0 ? gib(UInt64($0)) + " free" : nil } ?? "unknown", ratio: disk)
                let top = sample.processes.filter { $0.residentBytes != nil }.max { ($0.residentBytes ?? 0) < ($1.residentBytes ?? 0) }
                if let top, let name = top.name, let resident = top.residentBytes { setMonitor(7, label: "Top RSS", detail: String(name.prefix(24)) + " · " + gib(resident) + (sample.processCountTruncated ? " · partial" : "")) } else { setMonitor(7, label: "Top RSS", detail: "unknown") }
            } else {
                setMonitor(4, label: "Guest CPU", detail: "unknown"); setMonitor(5, label: "Guest RAM", detail: "unknown"); setMonitor(6, label: "Guest disk", detail: "unknown"); setMonitor(7, label: "Top RSS", detail: "unknown")
            }
        } else {
            setMonitor(3, label: "GUEST OS", detail: session == nil ? "not authorized" : "waiting for helper")
            setMonitor(4, label: "Guest CPU", detail: "unknown"); setMonitor(5, label: "Guest RAM", detail: "unknown"); setMonitor(6, label: "Guest disk", detail: "unknown"); setMonitor(7, label: "Top RSS", detail: "unknown")
        }
        // One lightweight guest sample per six seconds while menu is open;
        // never obtain consent automatically, never overlap a guest menu operation.
        guard allowGuestSample, sampleTicks % 2 == 1, activeGuest, !telemetryInFlight, let session else { return }
        telemetryInFlight = true
        let generation = monitorGeneration, id = controller.instanceID, sessionID = session.id
        Task {
            defer { telemetryInFlight = false }
            guard let reply = try? await controller.ownerGuest(.telemetry), let sample = reply.telemetry,
                  monitorOpen, monitorGeneration == generation, controller.instanceID == id, controller.activeAgent?.id == sessionID else { return }
            priorGuest = latestGuest; latestGuest = sample
        }
    }
    private func exposeRoute(port: UInt16?, pending: Bool) {
        guard activeGuest, !telemetryInFlight else { return }
        let proposed = port ?? fields("Expose guest port", values: [("Guest port", "80")]).flatMap { UInt16($0[0]) }
        guard let proposed, proposed > 0 else { return }
        let direct = confirm("Use private .lorybird hostname?", "Direct hostname maps to the authenticated private guest IP and permits every guest port the host can reach. Cancel uses only a loopback SSH tunnel for the requested port. The scoped macOS resolver must already exist; no DNS settings are changed automatically.")
        let panel = NSOpenPanel(); panel.canChooseFiles = true; panel.canChooseDirectories = false; panel.message = "Select the owner-approved private SSH key for this guest (not copied into VM)"
        NSApp.activate(ignoringOtherApps: true)
        guard withModalPresentation({ panel.runModal() }) == .OK, let identity = panel.url else { return }
        guestOperation = true
        Task {
            defer { guestOperation = false }
            do { let route = try await controller.ownerExpose(port: proposed, identity: identity, direct: direct, pending: pending); showJSON(route, title: "Guest address · HTTP service not yet tested") }
            catch { inform("Route unavailable", error.localizedDescription) }
        }
    }
    private func showSetup() {
        if setupWindow == nil {
            let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 540, height: 405), styleMask: [.titled, .closable], backing: .buffered, defer: false)
            window.title = "Lorybird · Setup"; window.delegate = self; window.isReleasedWhenClosed = false
            let stack = NSStackView(); stack.orientation = .vertical; stack.alignment = .leading; stack.spacing = 12
            let title = NSTextField(labelWithString: "Prepare a local virtual machine")
            title.font = .systemFont(ofSize: 20, weight: .semibold)
            let description = NSTextField(wrappingLabelWithString: "Select your existing macOS restore image, then explicitly authorize the local CLI if you want an agent to manage Lorybird-owned guests. No installation, download or network exposure occurs here. If the menu bar is crowded or hidden, open the same native management menu below.")
            let status = NSTextField(wrappingLabelWithString: "")
            status.textColor = .secondaryLabelColor; setupStatus = status
            let image = NSButton(title: "Choose local IPSW…", target: self, action: #selector(setupChooseIPSW)); setupIPSWButton = image
            let permission = NSButton(title: "Authorize CLI management…", target: self, action: #selector(setupAuthorize)); setupAuthorizationButton = permission
            let guestConsole = NSButton(title: "Open guest console…", target: self, action: #selector(setupOpenConsole)); setupConsoleButton = guestConsole
            let management = NSButton(title: "Open VM management menu…", target: self, action: #selector(setupManagement(_:)))
            let close = NSButton(title: "Close setup", target: self, action: #selector(setupClose))
            for view in [title, description, status, image, permission, guestConsole, management, close] { stack.addArrangedSubview(view) }
            guard let content = window.contentView else { return }
            content.addSubview(stack); stack.translatesAutoresizingMaskIntoConstraints = false
            NSLayoutConstraint.activate([stack.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 24), stack.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -24), stack.topAnchor.constraint(equalTo: content.topAnchor, constant: 24), description.widthAnchor.constraint(equalTo: stack.widthAnchor), status.widthAnchor.constraint(equalTo: stack.widthAnchor)])
            setupWindow = window; window.center()
        }
        refreshSetup(); showInDock(); NSApp.activate(ignoringOtherApps: true); setupWindow?.makeKeyAndOrderFront(nil); refreshActivationPolicy()
    }
    private func refreshSetup() {
        let image = controller.restoreImage.map { "Restore image: \($0.lastPathComponent)" } ?? "Restore image: not selected"
        let permission = controller.managementAgent == nil ? "CLI management: not authorized" : "CLI management: authorized (30-minute lease)"
        setupStatus?.stringValue = ["Guest: \(controller.phase)", image, permission, pendingOwnerPrompt.map { "Waiting for owner confirmation: \($0)" }, controller.error].compactMap { $0 }.joined(separator: "\n")
        setupIPSWButton?.isEnabled = !controller.installed && controller.ownerCanEdit
        setupAuthorizationButton?.isEnabled = pendingOwnerPrompt == nil && controller.managementAgent == nil && !ownerInput
        setupConsoleButton?.isEnabled = pendingOwnerPrompt == nil && !guestOperation && !telemetryInFlight && (controller.running || controller.vm?.state == .paused)
    }
    @objc private func setupChooseIPSW() { chooseIPSW(); refreshSetup() }
    @objc private func setupAuthorize() { requestManagementAuthorization() }
    private func requestManagementAuthorization() {
        guard controller.managementAgent == nil && !ownerInput else { return }
        requestOwnerConfirmation("Authorize local lifecycle management?", "30 minutes; Lorybird-owned VMs only, not host execution.") { [weak self] in
            guard let self, self.controller.managementAgent == nil, !self.ownerInput else { return }
            self.controller.allowManagement(); self.refreshSetup()
        }
    }
    private func requestForceStop(pending: Bool) {
        guard !controller.busy, let vm = controller.vm, vm.canStop, let id = controller.instanceID else { return }
        let identity = ObjectIdentifier(vm)
        requestOwnerConfirmation("Force stop selected guest?", "Only VM \(id.uuidString.prefix(8).lowercased()) will stop. Unsaved guest work may be lost.") { [weak self] in
            guard let self, !self.controller.busy, self.controller.instanceID == id, let current = self.controller.vm, ObjectIdentifier(current) == identity, current.canStop else { return }
            self.releaseConsole(); Task { if pending { await self.controller.confirmForceStopAll() } else { await self.controller.forceStop() } }
        }
    }
    @objc private func setupOpenConsole() { takeControl(); refreshSetup() }
    @objc private func setupManagement(_ sender: NSButton) {
        menu.popUp(positioning: nil, at: NSPoint(x: sender.bounds.minX, y: sender.bounds.minY), in: sender)
    }
    @objc private func setupClose() { setupWindow?.close() }
    private func requestOwnerConfirmation(_ title: String, _ detail: String, approved: @escaping () -> Void) {
        guard pendingOwnerPrompt == nil, modalPresentationDepth == 0 else { return }
        pendingOwnerPrompt = title; refreshSetup()
        // Present after the originating menu tracking/action returns. Only one owner sheet can exist.
        DispatchQueue.main.async { [weak self] in
            guard let self else { return }
            self.showSetup()
            guard let window = self.setupWindow, window.attachedSheet == nil else {
                self.pendingOwnerPrompt = nil; self.refreshSetup(); return
            }
            let alert = NSAlert(); alert.messageText = title; alert.informativeText = detail
            alert.addButton(withTitle: "Continue"); alert.addButton(withTitle: "Cancel")
            alert.beginSheetModal(for: window) { [weak self] response in
                guard let self else { return }
                self.pendingOwnerPrompt = nil; self.refreshSetup()
                if response == .alertFirstButtonReturn { approved() }
            }
        }
    }
    private func reviewGuestHandoff() {
        guard ownerInput, !guestOperation, !telemetryInFlight else { return }
        do {
            let receipt = try controller.guestEnrollmentAcceptance()
            guard let deadline = controller.pendingEnrollment?.enrollmentReviewDeadline else { throw WireError.revoked }
            let expiry = DateFormatter.localizedString(from: deadline, dateStyle: .none, timeStyle: .medium)
            requestOwnerConfirmation("Release console and activate guest session?", receipt.review + "\nFixed owner review deadline: \(expiry). No automatic renewal.") { [weak self] in
                guard let self, self.ownerInput, self.controller.instanceID == receipt.offer.instance else { return }
                guard (try? self.controller.guestEnrollmentAcceptance()) == receipt else {
                    self.inform("Guest review expired or changed", "No guest authority granted. The owner console stays open."); return
                }
                self.activatingHandoff = true; defer { self.activatingHandoff = false }
                self.releaseConsole()
                self.attempt { try self.controller.activateGuestEnrollment(receipt, consoleReleased: !self.ownerInput && self.console == nil, ownerConfirmed: true) }
            }
        } catch { inform("Guest consent not ready", "Run the pending guest helper and explicitly approve its scope inside the guest first.") }
    }
    private func takeControl() {
        if let console { showInDock(); NSApp.activate(ignoringOtherApps: true); console.makeKeyAndOrderFront(nil); return }
        guard !guestOperation, let vm = controller.vm, controller.running || vm.state == .paused else { return }
        let identity = ObjectIdentifier(vm)
        if controller.autoConsoleAllowed() { completeConsoleTakeover(identity, automatic: true); return }
        requestOwnerConfirmation("Take manual guest control?", "Revokes the ordinary guest lease before attaching display. A remembered local lifecycle scope may retain read-only status. Already executing events or separately authenticated SSH sessions may have completed or remain open. Resume agent access explicitly after releasing this console.") { [weak self] in self?.completeConsoleTakeover(identity, automatic: false) }
    }
    private func completeConsoleTakeover(_ identity: ObjectIdentifier, automatic: Bool) {
        guard !guestOperation, let vm = controller.vm, ObjectIdentifier(vm) == identity, controller.running || vm.state == .paused else { return }
        controller.clearBaseVerification()
        if automatic {
            guestOperation = true
            Task {
                do {
                    let deadline = Date().addingTimeInterval(15)
                    while self.telemetryInFlight, Date() < deadline { try await Task.sleep(nanoseconds: 100_000_000) }
                    guard !self.telemetryInFlight else { throw WireError.timeout }
                    try await self.controller.beginAutomaticConsole()
                    self.guestOperation = false
                    guard let current = self.controller.vm, ObjectIdentifier(current) == identity, self.controller.running || current.state == .paused else { self.controller.endOwnerConsole(); return }
                    self.attachOwnerConsole(current)
                } catch { self.guestOperation = false; self.inform("Guest control not yet available", "Current guest operation or exact authority could not be safely fenced. Wait and open the console again.") }
            }
            return
        }
        controller.setOwnerConsoleActive(true); controller.suspendManagementForOwner(); controller.revokeAgent()
        guard controller.activeAgent == nil else { controller.endOwnerConsole(); return }
        attachOwnerConsole(vm)
    }
    private func attachOwnerConsole(_ vm: VZVirtualMachine) {
        ownerInput = true
        if console == nil {
            let view = VZVirtualMachineView(); view.virtualMachine = vm; view.capturesSystemKeys = false; view.automaticallyReconfiguresDisplay = true
            let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1100, height: 700), styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
            window.title = "Lorybird · \(shortID ?? "Guest") · Owner control"; window.contentView = view; window.delegate = self; window.isReleasedWhenClosed = false; console = window; window.center()
        }
        showInDock(); NSApp.activate(ignoringOtherApps: true); console?.makeKeyAndOrderFront(nil); refreshActivationPolicy()
    }
    private func requestConsoleRelease() {
        guard controller.pendingEnrollment != nil, ownerInput else { releaseConsole(); return }
        if (try? controller.guestEnrollmentAcceptance()) != nil {
            reviewGuestHandoff(); return
        }
        requestOwnerConfirmation("Cancel pending guest handoff?", "Guest consent is not yet ready. Closing the console cancels the offer; no guest commands will become authorized.") { [weak self] in
            self?.controller.cancelGuestEnrollment(); self?.releaseConsole()
        }
    }
    private func releaseConsole() { console?.close(); console = nil; ownerInput = false }
    func windowShouldClose(_ sender: NSWindow) -> Bool {
        guard sender === console, controller.pendingEnrollment != nil, ownerInput, !activatingHandoff else { return true }
        requestConsoleRelease(); return false
    }
    func windowWillClose(_ notification: Notification) {
        guard let window = notification.object as? NSWindow else { return }
        if window === console { console = nil; ownerInput = false; controller.revokeClipboardSharing(); if !activatingHandoff { controller.cancelGuestEnrollment() }; controller.endOwnerConsole() }
        refreshActivationPolicy(excluding: window)
    }
    func windowDidMiniaturize(_ notification: Notification) { refreshActivationPolicy() }
    func windowDidDeminiaturize(_ notification: Notification) { refreshActivationPolicy() }
    func windowDidBecomeKey(_ notification: Notification) { refreshActivationPolicy() }
    private func attempt(_ body: () throws -> Void) { do { try body() } catch { inform("Action unavailable", error.localizedDescription) } }
    private func inform(_ title: String, _ detail: String) {
        NSApp.activate(ignoringOtherApps: true)
        let alert = NSAlert(); alert.messageText = title
        let text = NSTextView(frame: NSRect(x: 0, y: 0, width: 480, height: 240)); text.string = detail.isEmpty ? "No recorded observations" : detail; text.isEditable = false; text.isSelectable = true
        let scroll = NSScrollView(frame: text.frame); scroll.documentView = text; scroll.hasVerticalScroller = true; text.isVerticallyResizable = true; text.autoresizingMask = [.width]
        alert.accessoryView = scroll; alert.addButton(withTitle: "Close"); _ = withModalPresentation { alert.runModal() }
    }
    private func confirm(_ title: String, _ detail: String) -> Bool {
        guard modalPresentationDepth == 0, pendingOwnerPrompt == nil else { return false }
        NSApp.activate(ignoringOtherApps: true)
        let alert = NSAlert(); alert.messageText = title; alert.informativeText = detail; alert.addButton(withTitle: "Continue"); alert.addButton(withTitle: "Cancel"); return withModalPresentation { alert.runModal() } == .alertFirstButtonReturn
    }
    private func fields(_ title: String, values: [(String, String)]) -> [String]? {
        NSApp.activate(ignoringOtherApps: true)
        let alert = NSAlert(); alert.messageText = title
        let rowHeight: CGFloat = 34, width: CGFloat = 420, labelWidth: CGFloat = 172
        let form = NSView(frame: NSRect(x: 0, y: 0, width: width, height: CGFloat(values.count) * rowHeight))
        var entries = [NSTextField]()
        for (index, pair) in values.enumerated() {
            let y = CGFloat(values.count - index - 1) * rowHeight
            let label = NSTextField(labelWithString: pair.0)
            label.frame = NSRect(x: 0, y: y + 6, width: labelWidth, height: 22)
            label.alignment = .left; label.lineBreakMode = .byTruncatingTail
            let field = NSTextField(string: pair.1)
            field.frame = NSRect(x: labelWidth + 8, y: y + 5, width: width - labelWidth - 8, height: 24)
            field.setAccessibilityLabel(pair.0)
            form.addSubview(label); form.addSubview(field); entries.append(field)
        }
        alert.accessoryView = form; alert.addButton(withTitle: "Apply"); alert.addButton(withTitle: "Cancel")
        alert.layout()
        if let first = entries.first { alert.window.initialFirstResponder = first }
        return withModalPresentation { alert.runModal() } == .alertFirstButtonReturn ? entries.map(\.stringValue) : nil
    }
    private func configure() {
        let current = controller.settings
        guard let values = fields("Configure powered-off VM", values: [("vCPU", String(current.cpu)), ("Memory GiB", String(current.memoryGiB)), ("Disk GiB", String(current.diskGiB)), ("Width", String(current.width)), ("Height", String(current.height)), ("Guest NAT (yes/no)", current.network ? "yes" : "no")]), let cpu = Int(values[0]), let memory = Int(values[1]), let disk = Int(values[2]), let width = Int(values[3]), let height = Int(values[4]), ["yes","no"].contains(values[5]) else { return }
        var config = current; config.cpu = cpu; config.memoryGiB = memory; config.diskGiB = disk; config.width = width; config.height = height; config.network = values[5] == "yes"
        attempt { try controller.ownerConfigure(config) }
    }
    private func chooseIPSW() {
        NSApp.activate(ignoringOtherApps: true)
        let panel = NSOpenPanel(); panel.canChooseDirectories = false
        if withModalPresentation({ panel.runModal() }) == .OK, panel.url?.pathExtension.lowercased() == "ipsw" { controller.restoreImage = panel.url }
    }
    private func addShare() {
        guard let values = fields("Add live share", values: [("Share name", "Data"), ("Guest write access (yes/no)", "no")]), ["yes","no"].contains(values[1]) else { return }
        let panel = NSOpenPanel(); panel.canChooseDirectories = true; panel.canChooseFiles = false
        if withModalPresentation({ panel.runModal() }) == .OK, let url = panel.url { attempt { try controller.ownerAddShare(values[0], path: url.path, writable: values[1] == "yes") } }
    }
    private func capture(base: Bool) {
        guard let values = fields(base ? "Name sanitized base" : "Name offline snapshot", values: [("Name", base ? "Golden base" : "Snapshot")]) else { return }
        if base { guard confirm("Confirm sanitized golden base", "Guest has no personal data or reusable private secrets. Clone credentials must be rotated.") else { return }; controller.baseSanitizedAttestation = true }
        attempt { try controller.ownerSnapshot(SnapshotRequest(action: base ? "prepareBase" : "create", name: values[0])) }
    }
    private func copyGuest(direction: String) {
        guard let values = fields("Copy \(direction) · existing names refused", values: [("Relative source", ""), ("Relative destination", "")]) else { return }
        guest(.copy, title: "Transfer \(direction)", copy: CopyRequest(source: values[0], destination: values[1], direction: direction))
    }
    private func toggleClipboardSharing() {
        if controller.clipboardSession != nil { controller.revokeClipboardSharing(); return }
        guard ownerInput, controller.running, let id = controller.instanceID else { return }
        requestOwnerConfirmation("Enable Clipboard Sharing?", "VM \(id.uuidString.prefix(8).lowercased()) · automatic bidirectional plain text up to 4 KiB. Clipboard content may be sensitive. No initial transfer, no shell or file permissions; separate guest consent required. Turn off any time.") { [weak self] in
            guard let self, self.ownerInput, self.controller.running, self.controller.instanceID == id else { return }
            self.attempt { try self.controller.prepareClipboardSharing() }
        }
    }
    private func copyText(_ value: String) { NSPasteboard.general.clearContents(); NSPasteboard.general.setString(value, forType: .string) }
    private func showJSON<T: Encodable>(_ value: T, title: String) {
        let encoder = JSONEncoder(); encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        do { let bytes = try encoder.encode(value); inform(title, String(decoding: bytes, as: UTF8.self)) } catch { inform("Cannot display result", error.localizedDescription) }
    }
    private func guest(_ operation: Command.Operation, title: String, copy: CopyRequest? = nil, logs: LogRequest? = nil) {
        guard activeGuest, !telemetryInFlight else { inform("Guest busy", "Wait for the current monitoring sample."); return }; guestOperation = true
        Task {
            defer { guestOperation = false }
            do {
                let reply = try await controller.ownerGuest(operation, copy: copy, logs: logs)
                if operation == .screenshot {
                    guard let png = reply.png else { inform("Screenshot unavailable", "Guest helper returned no image"); return }
                    let panel = NSSavePanel(); panel.nameFieldStringValue = "lorybird-\(shortID ?? "guest").png"
                    if withModalPresentation({ panel.runModal() }) == .OK, let url = panel.url { try png.write(to: url, options: [.withoutOverwriting]) }
                } else if let result = reply.telemetry { showJSON(result, title: title) }
                else if let result = reply.logs { showJSON(result, title: title) }
                else if let result = reply.copyResult { showJSON(result, title: title) }
                else { inform(title, reply.message) }
            } catch { inform("Guest action unavailable", error.localizedDescription) }
        }
    }
}

@main struct LorybirdApp {
    @MainActor static func main() {
        let app = NSApplication.shared
        let delegate = MenuApplication()
        app.delegate = delegate
        withExtendedLifetime(delegate) { app.run() }
    }
}
