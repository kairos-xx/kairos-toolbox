import AppKit
import Combine
import Foundation
import Darwin
import CryptoKit
import Virtualization
import LorybirdProtocol

struct VMSettings: Codable {
    var cpu = 4
    var memoryGiB = 8
    var diskGiB = 64
    var width = 1440
    var height = 900
    var sharePath: String?
    var shareWritable = false
    var extraShares: [SharedFolder]?
    var network = false
}

private struct InstalledVM: Codable {
    let settings: VMSettings
    let hardware: Data
    let identifier: Data
    var needsProvisioning: Bool? = nil
    var instanceID: UUID? = nil
    var osSeed: Bool? = nil
    var osSeedSnapshotID: UUID? = nil
    var parentSnapshotID: UUID? = nil
}

@MainActor final class VMController: NSObject, ObservableObject, VZVirtualMachineDelegate {
    @Published var settings = VMSettings()
    @Published private(set) var vm: VZVirtualMachine?
    @Published private(set) var phase = "Not installed" { didSet { lifecycle.append((Date(), phase)); if lifecycle.count > 256 { lifecycle.removeFirst(lifecycle.count - 256) } } }
    private var lifecycle = [(Date, String)]()
    @Published private(set) var busy = false
    @Published private(set) var installed = false
    @Published private(set) var error: String?
    @Published private(set) var installerProgress: Progress?
    @Published private(set) var activeAgent: AgentSession?
    @Published private(set) var pendingEnrollment: AgentSession?
    @Published private(set) var pendingGuestReviewReady = false
    @Published private(set) var clipboardSession: ClipboardSession?
    @Published private(set) var clipboardSharing = false
    @Published private(set) var clipboardFailure: (instance: UUID, message: String)?
    @Published private(set) var managementAgent: AgentSession?
    @Published private(set) var rememberedOwnerPolicy: RememberedOwnerPolicy?
    @Published private(set) var managementIsRemembered = false
    private var ownerConsoleActive = false
    private var suspendedAgentID: UUID?
    @Published private(set) var pendingShare: SharedFolder?
    @Published var baseSanitizedAttestation = false
    @Published private(set) var needsProvisioning = false
    @Published private(set) var instanceID: UUID?
    @Published private(set) var pendingForceStop = false
    private var restartSession: UUID?
    private var ownerRestart: UUID?
    @Published private(set) var verifiedBaseProfile: String?
    @Published private(set) var pendingForward: UInt16?
    @Published private(set) var routeStatus = ""
    private var pendingForwardSession: UUID?
    private let localRoutes = LocalRoutes()
    var exposedRoutes: [LocalRoute] { localRoutes.rows }
    private var verifiedBaseInstance: UUID?
    private var verifiedBaseAt: Date?
    private struct ConnectionPointer: Codable { let session: UUID; let vmID: UUID?; let descriptor: String; let expiry: Date }
    private var pendingShareSession: UUID?
    @Published private(set) var exchangePath: URL?
    @Published var restoreImage: URL?
    private var installer: VZMacOSInstaller?
    private var queuedLifecycle = false
    private var installedInfo: InstalledVM?
    private var root: URL
    private let homeRoot: URL
    private let bridgeRoot: URL
    private let gib: UInt64 = 1 << 30

    override init() {
        let home = FileManager.default.homeDirectoryForCurrentUser
        homeRoot = home.appendingPathComponent("Library/Application Support/Lorybird", isDirectory: true)
        root = homeRoot.appendingPathComponent("VM", isDirectory: true)
        bridgeRoot = homeRoot.appendingPathComponent("Bridge", isDirectory: true)
        super.init()
        if let value = try? Bridge.decode(UUID.self, at: homeRoot.appendingPathComponent("active-instance.json"), max: 4096) {
            let selected = homeRoot.appendingPathComponent("Instances", isDirectory: true).appendingPathComponent(value.uuidString, isDirectory: true)
            if selected.path == selected.resolvingSymlinksInPath().path, FileManager.default.fileExists(atPath: selected.appendingPathComponent("installed.json").path) { root = selected }
        }
        let metadata = root.appendingPathComponent("installed.json")
        if let data = try? Data(contentsOf: metadata), let saved = try? JSONDecoder().decode(InstalledVM.self, from: data) {
            installedInfo = saved; settings = saved.settings; installed = true; instanceID = saved.instanceID; needsProvisioning = saved.needsProvisioning == true; phase = saved.osSeed == true ? "VM0 protected — capture or fork offline" : "Ready"
        }
        if let path = settings.sharePath { exchangePath = URL(fileURLWithPath: path, isDirectory: true) }
    }

    var isOSSeed: Bool { installedInfo?.osSeed == true }
    var canCaptureOSSeed: Bool { isOSSeed && installedInfo?.osSeedSnapshotID == nil && ownerCanEdit && sharedFolders().isEmpty && !settings.network }
    var canStart: Bool { installed && !isOSSeed && !busy && (vm == nil || vm?.state == .stopped) }
    var running: Bool { vm?.state == .running }
    private func refuse(_ message: String) -> NSError { NSError(domain: "Lorybird", code: 1, userInfo: [NSLocalizedDescriptionKey: message]) }
    private func privateDirectory(_ url: URL) throws {
        try FileManager.default.createDirectory(at: url, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
    }
    private func secureShare(_ path: String) throws -> URL {
        let url = URL(fileURLWithPath: path, isDirectory: true).standardizedFileURL
        guard url.path == url.resolvingSymlinksInPath().path,
              url.path != "/", url.path != FileManager.default.homeDirectoryForCurrentUser.path,
              !root.path.hasPrefix(url.path + "/"), !bridgeRoot.path.hasPrefix(url.path + "/"),
              (try url.resourceValues(forKeys: [.isDirectoryKey])).isDirectory == true else {
            throw refuse("Choose a narrow, real exchange folder, not a system/home/VM ancestor or symbolic link.")
        }
        return url
    }
    func chooseExchange() {
        guard !isOSSeed, !busy, vm == nil || vm?.state == .stopped else { return }
        let picker = NSOpenPanel(); picker.canChooseFiles = false; picker.canChooseDirectories = true; picker.canCreateDirectories = true
        if picker.runModal() == .OK, let url = picker.url {
            let old = settings, oldExchange = exchangePath
            do { let selected = try secureShare(url.path); settings.sharePath = selected.path; exchangePath = selected; try persistSettings() }
            catch { settings = old; exchangePath = oldExchange; self.error = error.localizedDescription }
        }
    }
    /// Detach the primary Exchange without deleting or modifying its host directory.
    func ownerDetachExchange() throws {
        guard ownerCanEdit, !isOSSeed, settings.sharePath != nil else { throw refuse("Power off the VM and select an existing Exchange first") }
        let old = settings, oldExchange = exchangePath
        settings.sharePath = nil; settings.shareWritable = false; exchangePath = nil
        do { try persistSettings() } catch { settings = old; exchangePath = oldExchange; throw error }
    }
    func importFile() {
        do {
            guard let exchangePath else { throw refuse("Select an exchange folder first.") }
            let dest = try secureShare(exchangePath.path)
            let picker = NSOpenPanel(); picker.canChooseDirectories = false; picker.allowsMultipleSelection = true
            guard picker.runModal() == .OK else { return }
            for source in picker.urls {
                let proposed = dest.appendingPathComponent(source.lastPathComponent)
                guard !FileManager.default.fileExists(atPath: proposed.path),
                      (try source.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey])).isRegularFile == true,
                      (try source.resourceValues(forKeys: [.isSymbolicLinkKey])).isSymbolicLink != true else { throw refuse("Only regular files with unused names are imported.") }
                try FileManager.default.copyItem(at: source, to: proposed)
            }
        } catch { self.error = error.localizedDescription }
    }
    func revealExchange() { if let url = exchangePath { NSWorkspace.shared.open(url) } }
    func exportFile() {
        do {
            guard let exchangePath else { throw refuse("Select an exchange folder first.") }
            let folder = try secureShare(exchangePath.path)
            let source = NSOpenPanel(); source.directoryURL = folder; source.canChooseDirectories = false
            guard source.runModal() == .OK, let file = source.url else { return }
            guard file.deletingLastPathComponent().standardizedFileURL.path == folder.path,
                  file.resolvingSymlinksInPath().path == file.path,
                  (try file.resourceValues(forKeys: [.isRegularFileKey])).isRegularFile == true else { throw refuse("Select a regular file directly in the exchange folder.") }
            let destination = NSSavePanel(); destination.nameFieldStringValue = file.lastPathComponent
            guard destination.runModal() == .OK, let url = destination.url else { return }
            guard !FileManager.default.fileExists(atPath: url.path) else { throw refuse("Choose a new export filename.") }
            try FileManager.default.copyItem(at: file, to: url)
        } catch { self.error = error.localizedDescription }
    }

    private func configuration(info: InstalledVM, installing: Bool) throws -> VZVirtualMachineConfiguration {
        let config = VZVirtualMachineConfiguration()
        guard let hardware = VZMacHardwareModel(dataRepresentation: info.hardware), hardware.isSupported,
              let identifier = VZMacMachineIdentifier(dataRepresentation: info.identifier) else { throw refuse("The stored macOS hardware model is not supported on this Mac.") }
        let platform = VZMacPlatformConfiguration(); platform.hardwareModel = hardware; platform.machineIdentifier = identifier
        let auxiliary = root.appendingPathComponent("AuxiliaryStorage")
        platform.auxiliaryStorage = installing ? try VZMacAuxiliaryStorage(creatingStorageAt: auxiliary, hardwareModel: hardware, options: []) : VZMacAuxiliaryStorage(url: auxiliary)
        config.platform = platform; config.bootLoader = VZMacOSBootLoader()
        config.cpuCount = settings.cpu; config.memorySize = UInt64(settings.memoryGiB) * gib
        let disk = try VZDiskImageStorageDeviceAttachment(url: root.appendingPathComponent("Disk.img"), readOnly: false)
        config.storageDevices = [VZVirtioBlockDeviceConfiguration(attachment: disk)]
        let graphics = VZMacGraphicsDeviceConfiguration()
        graphics.displays = [VZMacGraphicsDisplayConfiguration(widthInPixels: settings.width, heightInPixels: settings.height, pixelsPerInch: 110)]
        config.graphicsDevices = [graphics]; config.keyboards = [VZMacKeyboardConfiguration()]; config.pointingDevices = [VZMacTrackpadConfiguration()]
        if settings.network { let net = VZVirtioNetworkDeviceConfiguration(); net.attachment = VZNATNetworkDeviceAttachment(); config.networkDevices = [net] }
        // Guest exchange and agent inbox are separate named mounts; no host root is shared.
        var shares = [String: VZSharedDirectory]()
        if let path = settings.sharePath { shares["Exchange"] = VZSharedDirectory(url: try secureShare(path), readOnly: !settings.shareWritable) }
        for extra in settings.extraShares ?? [] { shares[extra.name] = VZSharedDirectory(url: try secureShare(extra.path), readOnly: !extra.writable) }
        let share = VZVirtioFileSystemDeviceConfiguration(tag: VZVirtioFileSystemDeviceConfiguration.macOSGuestAutomountTag)
        if !shares.isEmpty { share.share = VZMultipleDirectoryShare(directories: shares) }
        config.directorySharingDevices = [share]
        try config.validate(); return config
    }
    private func validateResources(_ settings: VMSettings, minCPU: Int, minRAM: UInt64) throws {
        let hostRAM = ProcessInfo.processInfo.physicalMemory
        guard settings.cpu >= minCPU, settings.cpu <= ProcessInfo.processInfo.activeProcessorCount - 2,
              settings.memoryGiB > 0, settings.memoryGiB <= Int(hostRAM / gib / 2), UInt64(settings.memoryGiB) * gib >= minRAM,
              UInt64(settings.memoryGiB) * gib <= hostRAM / 2,
              (640...3840).contains(settings.width), (480...2160).contains(settings.height),
              (64...512).contains(settings.diskGiB) else { throw refuse("Resource settings exceed safe limits or the restore image minimum.") }
    }
    func install() async {
        guard !installed, !busy, let restoreImage, VZVirtualMachine.isSupported else { return }
        busy = true; error = nil; phase = "Inspecting local restore image"; defer { busy = false; installer = nil; installerProgress = nil }
        do {
            guard sharedFolders().isEmpty, !settings.network else { throw refuse("Clean VM0 installation forbids network or shared folders") }
            guard restoreImage.isFileURL, restoreImage.pathExtension.lowercased() == "ipsw" else { throw refuse("Choose a local .ipsw restore image.") }
            let image = try await VZMacOSRestoreImage.image(from: restoreImage)
            guard image.isSupported, let requirements = image.mostFeaturefulSupportedConfiguration else { throw refuse("Restore image is unsupported on this host.") }
            try validateResources(settings, minCPU: requirements.minimumSupportedCPUCount, minRAM: requirements.minimumSupportedMemorySize)
            let fm = FileManager.default
            guard !fm.fileExists(atPath: root.path) else { throw refuse("A VM directory already exists. Recover it manually; installation never overwrites it.") }
            let free = try root.deletingLastPathComponent().deletingLastPathComponent().resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey]).volumeAvailableCapacityForImportantUsage ?? 0
            guard free >= Int64(UInt64(settings.diskGiB + 20) * gib) else { throw refuse("Insufficient space: requested disk plus a 20 GiB host reserve is required.") }
            try fm.createDirectory(at: root.deletingLastPathComponent(), withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
            try privateDirectory(root)
            if !fm.fileExists(atPath: bridgeRoot.path) { try privateDirectory(bridgeRoot) }
            let disk = root.appendingPathComponent("Disk.img")
            guard fm.createFile(atPath: disk.path, contents: nil, attributes: [.posixPermissions: 0o600]) else { throw refuse("Cannot create a new disk image.") }
            let fh = try FileHandle(forWritingTo: disk); try fh.truncate(atOffset: UInt64(settings.diskGiB) * gib); try fh.close()
            let identity = try instanceID ?? allocateID()
            let info = InstalledVM(settings: settings, hardware: requirements.hardwareModel.dataRepresentation, identifier: VZMacMachineIdentifier().dataRepresentation, instanceID: identity, osSeed: true)
            instanceID = identity
            let machine = VZVirtualMachine(configuration: try configuration(info: info, installing: true)); vm = machine; machine.delegate = self
            let installing = VZMacOSInstaller(virtualMachine: machine, restoringFromImageAt: restoreImage); installer = installing; installerProgress = installing.progress
            phase = "Installing macOS"; try await installing.install()
            try Bridge.write(info, to: root.appendingPathComponent("installed.json"), max: Bridge.maxRequest)
            installedInfo = info; installed = true; phase = "VM0 installed — capture offline before cloning"
            if root.lastPathComponent != "VM" { try JSONEncoder().encode(identity).write(to: homeRoot.appendingPathComponent("active-instance.json"), options: .atomic) }
        } catch { self.error = error.localizedDescription; phase = "Installation failed — files preserved" }
    }
    func start() async {
        clearBaseVerification()
        guard canStart, let info = installedInfo else { return }; busy = true; defer { busy = false }
        do {
            try validateResources(settings, minCPU: Int(VZVirtualMachineConfiguration.minimumAllowedCPUCount), minRAM: VZVirtualMachineConfiguration.minimumAllowedMemorySize)
            let machine = VZVirtualMachine(configuration: try configuration(info: info, installing: false)); vm = machine; machine.delegate = self
            try await machine.start(); phase = "Running"
            let updated = InstalledVM(settings: settings, hardware: info.hardware, identifier: info.identifier, needsProvisioning: needsProvisioning, instanceID: instanceID, osSeed: info.osSeed, osSeedSnapshotID: info.osSeedSnapshotID, parentSnapshotID: info.parentSnapshotID)
            do { try JSONEncoder().encode(updated).write(to: root.appendingPathComponent("installed.json"), options: .atomic); installedInfo = updated } catch { self.error = "Guest running; settings could not be saved: \(error.localizedDescription)" }
        } catch { self.error = error.localizedDescription; phase = "Start failed" }
    }
    func pause() async { guard let vm, vm.canPause, !busy else { return }; revokeAgent(); busy = true; defer { busy = false }; do { try await vm.pause(); phase = "Paused" } catch { self.error = error.localizedDescription } }
    func resume() async { guard let vm, vm.canResume, !busy else { return }; busy = true; defer { busy = false }; do { try await vm.resume(); phase = "Running" } catch { self.error = error.localizedDescription } }
    func shutdown() { ownerRestart = nil; requestShutdown() }
    private func requestShutdown() { guard !busy, let vm, vm.canRequestStop else { ownerRestart = nil; return }; revokeAgent(); do { try vm.requestStop(); phase = "Shutting down" } catch { ownerRestart = nil; self.error = error.localizedDescription } }
    func ownerRequestRestart() {
        guard !busy, vm?.canRequestStop == true, let instanceID else { return }
        restartSession = nil; ownerRestart = instanceID; requestShutdown()
    }
    func forceStop() async { guard !busy, let vm, vm.canStop else { return }; ownerRestart = nil; revokeAgent(); busy = true; defer { busy = false }; do { try await vm.stop(); phase = "Stopped" } catch { self.error = error.localizedDescription } }
    nonisolated func guestDidStop(_ virtualMachine: VZVirtualMachine) {
        let identity = ObjectIdentifier(virtualMachine)
        Task { @MainActor [weak self] in self?.guestStopped(identity) }
    }
    private func guestStopped(_ identity: ObjectIdentifier) {
        guard let vm, ObjectIdentifier(vm) == identity else { return }
        revokeAgent(); phase = isOSSeed ? "VM0 protected — capture or fork offline" : "Stopped"
        if let restart = ownerRestart, restart == instanceID { ownerRestart = nil; Task { await start() }; return }
        ownerRestart = nil
        if let restart = restartSession, managementAgent?.id == restart { restartSession = nil; Task { await start() } }
    }
    nonisolated func virtualMachine(_ virtualMachine: VZVirtualMachine, didStopWithError error: Error) {
        let identity = ObjectIdentifier(virtualMachine), message = error.localizedDescription
        Task { @MainActor [weak self] in
            guard let self, let vm = self.vm, ObjectIdentifier(vm) == identity else { return }
            self.ownerRestart = nil; self.revokeAgent(); self.error = message; self.phase = "Stopped with error"
        }
    }
    private func recordConnection(_ session: AgentSession, name: String) throws {
        let folder = homeRoot.appendingPathComponent("Connections", isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        guard folder.path == folder.resolvingSymlinksInPath().path else { throw WireError.invalid }
        let url = folder.appendingPathComponent(name + ".json")
        if FileManager.default.fileExists(atPath: url.path) {
            let old = try Bridge.decode(ConnectionPointer.self, at: url, max: 4096)
            guard old.expiry <= Date() || !FileManager.default.fileExists(atPath: old.descriptor) else { throw refuse("Another valid local session pointer already exists") }
            try FileManager.default.removeItem(at: url)
        }
        try Bridge.write(ConnectionPointer(session: session.id, vmID: session.vmID, descriptor: session.descriptor.path, expiry: session.expiry), to: url, max: 4096)
    }
    private func removeConnection(_ session: AgentSession, name: String) {
        let url = homeRoot.appendingPathComponent("Connections", isDirectory: true).appendingPathComponent(name + ".json")
        if let pointer = try? Bridge.decode(ConnectionPointer.self, at: url, max: 4096), pointer.session == session.id { try? FileManager.default.removeItem(at: url) }
    }
    func restoreRememberedOwnerControls() {
        rememberedOwnerPolicy = RememberedOwnerStore.load()
        if rememberedOwnerPolicy != nil { allowManagement(remembered: true) }
    }
    func rememberOwnerControls(instance: UUID) throws {
        guard instanceID == instance, installed, let identity = RememberedOwnerStore.identity else { throw WireError.invalid }
        let prior = rememberedOwnerPolicy
        let ids = (prior?.instanceIDs ?? []).union([instance]), auto = (prior?.autoConsoleIDs ?? []).union([instance])
        let policy = RememberedOwnerPolicy(uid: geteuid(), appIdentity: identity, instanceIDs: ids, autoConsoleIDs: auto)
        try RememberedOwnerStore.save(policy); rememberedOwnerPolicy = policy
        revokeManagementSession(revokeGuest: false); allowManagement(remembered: true)
    }
    func forgetOwnerControls() throws {
        rememberedOwnerPolicy = nil; revokeManagementSession(revokeGuest: true)
        try RememberedOwnerStore.forget()
    }
    func setOwnerConsoleActive(_ active: Bool) { ownerConsoleActive = active }
    func autoConsoleAllowed() -> Bool { guard let id = instanceID else { return false }; return rememberedOwnerPolicy?.autoConsole(instance: id) == true }
    func beginAutomaticConsole() async throws {
        guard autoConsoleAllowed(), let id = instanceID, !ownerConsoleActive else { throw WireError.revoked }
        ownerConsoleActive = true; suspendManagementForOwner(); cancelGuestEnrollment(); revokeClipboardSharing()
        do {
            if let session = activeAgent {
                // No in-flight guest command is permitted to overlap owner input; require live helper fence acknowledgement.
                try session.suspendForOwner(instance: id); suspendedAgentID = session.id
                let deadline = Date().addingTimeInterval(5)
                while Date() < deadline, activeAgent?.id == session.id, instanceID == id, running {
                    if session.ownerFenceAcknowledged(instance: id) { return }
                    try await Task.sleep(nanoseconds: 100_000_000)
                }
                revokeAgent(); throw WireError.timeout
            }
        } catch { ownerConsoleActive = false; throw error }
    }
    func endOwnerConsole() {
        ownerConsoleActive = false
        guard let suspended = suspendedAgentID else { return }
        suspendedAgentID = nil
        guard autoConsoleAllowed(), let id = instanceID, let session = activeAgent, session.id == suspended, running else { revokeAgent(); return }
        do { try session.resumeAfterOwner(instance: id) } catch { revokeAgent(); self.error = "Previous guest scope could not safely resume" }
    }
    func allowManagement(remembered: Bool = false) {
        guard managementAgent == nil, !remembered || rememberedOwnerPolicy != nil else { return }
        do {
            let session = try AgentSession(management: { [weak self] command in
                // Socket worker never performs a host action itself. MainActor owns VZ.
                let result = ManagementReceipt()
                Task { @MainActor [weak self] in
                    guard result.claim(), let self, self.managementAgent?.id == command.session, (self.managementAgent?.expiry ?? .distantPast) > Date() else { result.complete(Reply(id: command.id, ok: false, message: "Management consent revoked")); return }
                    result.complete(self.managementRequest(command))
                }
                return result.wait(command: command)
            })
            try session.start(); do { try recordConnection(session, name: "management") } catch { session.revoke(); throw error }; managementAgent = session; managementIsRemembered = remembered
            Task { [weak self] in
                try? await Task.sleep(nanoseconds: 30 * 60 * 1_000_000_000)
                if let self, self.managementAgent?.id == session.id {
                    if self.managementIsRemembered, self.rememberedOwnerPolicy != nil, RememberedOwnerStore.load() == self.rememberedOwnerPolicy {
                        self.revokeManagementSession(revokeGuest: false); self.allowManagement(remembered: true)
                    } else { self.revokeManagement() }
                }
            }
        } catch { self.error = error.localizedDescription }
    }
    private func revokeManagementSession(revokeGuest: Bool) {
        pendingForward = nil; pendingForwardSession = nil
        if let session = managementAgent { removeConnection(session, name: "management"); session.revoke() }
        managementAgent = nil; managementIsRemembered = false; pendingShare = nil; pendingShareSession = nil; pendingForceStop = false; restartSession = nil
        if revokeGuest { revokeAgent() }
    }
    func revokeManagement() { revokeManagementSession(revokeGuest: true) }
    func suspendManagementForOwner() {
        if !managementIsRemembered { revokeManagementSession(revokeGuest: false) }
        // A remembered lifecycle lease stays active for read-only status; ownerConsoleActive fences mutations.
    }
    private func hostMetrics() -> HostMetrics {
        var usage = rusage()
        let available = getrusage(RUSAGE_SELF, &usage) == 0
        let disk = try? root.appendingPathComponent("Disk.img").resourceValues(forKeys: [.fileSizeKey, .fileAllocatedSizeKey])
        return HostMetrics(scope: "Lorybird host app only: VZ helper processes and guest utilization are not attributed; RSS is cumulative peak", hostAppPID: getpid(), appPeakRSSBytes: available ? UInt64(max(0, usage.ru_maxrss)) : nil, appUserCPUSeconds: available ? Double(usage.ru_utime.tv_sec) + Double(usage.ru_utime.tv_usec) / 1_000_000 : nil, appSystemCPUSeconds: available ? Double(usage.ru_stime.tv_sec) + Double(usage.ru_stime.tv_usec) / 1_000_000 : nil, configuredVCPU: settings.cpu, configuredMemoryBytes: UInt64(settings.memoryGiB) * gib, diskLogicalBytes: disk?.fileSize.map(Int64.init), diskAllocatedBytes: disk?.fileAllocatedSize.map(Int64.init))
    }
    func sharedFolders() -> [SharedFolder] {
        var folders = settings.extraShares ?? []
        if let path = settings.sharePath { folders.insert(SharedFolder(name: "Exchange", path: path, writable: settings.shareWritable), at: 0) }
        return folders
    }
    private func persistSettings() throws {
        guard let info = installedInfo else { return }
        let updated = InstalledVM(settings: settings, hardware: info.hardware, identifier: info.identifier, needsProvisioning: needsProvisioning, instanceID: instanceID, osSeed: info.osSeed, osSeedSnapshotID: info.osSeedSnapshotID, parentSnapshotID: info.parentSnapshotID)
        try JSONEncoder().encode(updated).write(to: root.appendingPathComponent("installed.json"), options: .atomic); installedInfo = updated
    }
    func approveShare() {
        guard !busy, let proposal = pendingShare, pendingShareSession == managementAgent?.id, (managementAgent?.expiry ?? .distantPast) > Date() else { return }
        let old = settings.extraShares
        defer { pendingShare = nil; pendingShareSession = nil }
        do {
            _ = try secureShare(proposal.path)
            guard !sharedFolders().contains(where: { $0.name == proposal.name }) else { throw refuse("Share name now exists") }
            settings.extraShares = (old ?? []) + [proposal]
            if running { try refreshShares(session: activeAgent) }; try persistSettings()
        } catch { settings.extraShares = old; if running { try? refreshShares(session: activeAgent) }; self.error = error.localizedDescription }
    }
    func rejectShare() { pendingShare = nil; pendingShareSession = nil }
    private func managementState() -> VMState {
        VMState(phase: phase, installed: installed, running: running, busy: busy, progress: installerProgress?.fractionCompleted, share: managementIsRemembered ? nil : settings.sharePath, writeAllowed: !managementIsRemembered && settings.shareWritable, guestConnectionFile: managementIsRemembered ? nil : activeAgent?.descriptor.path, metrics: hostMetrics(), shares: managementIsRemembered ? nil : sharedFolders(), instanceID: instanceID)
    }
    private func managementRequest(_ command: Command) -> Reply {
        do {
            if managementIsRemembered {
                guard let policy = rememberedOwnerPolicy, policy.allows(command: command, current: instanceID, ownerInput: ownerConsoleActive) else { throw refuse("Remembered local lifecycle scope does not authorize this action") }
            }
            switch command.operation {
            case .list:
                var rows = try registry().map(\.summary)
                if !installed, let id = instanceID { rows.append(InstanceSummary(id: id, selected: true, state: phase, cpu: settings.cpu, memoryGiB: settings.memoryGiB, diskGiB: settings.diskGiB)) }
                if managementIsRemembered, let policy = rememberedOwnerPolicy { rows = rows.filter { policy.instanceIDs.contains($0.id) } }
                return Reply(id: command.id, ok: true, message: "Owned instance registry; one active host VM at a time; uninstalled rows are pending only", instances: rows)
            case .stopAll:
                restartSession = nil
                if running { shutdown() }
                else if vm?.state == .paused, !busy { Task { await resume(); shutdown() } }
                return Reply(id: command.id, ok: true, message: "Graceful stop requested for active owned guest, if any; no host process kill", instances: try registry().map(\.summary))
            case .forceStopAll:
                guard !busy, vm?.canStop == true else { throw refuse("No active stoppable guest") }
                pendingForceStop = true; return Reply(id: command.id, ok: true, message: "Force stop requires explicit owner confirmation in Lorybird")
            case .select:
                guard let target = command.target else { throw WireError.invalid }; try select(target: target)
            default:
                if command.operation == .start, let target = command.target, !matches(target) { try select(target: target) }
                if ![Command.Operation.configure, .create, .snapshot].contains(command.operation) || installed {
                    if (command.operation != .snapshot || command.snapshot?.action == "create" || command.snapshot?.action == "prepareBase" || command.snapshot?.action == "captureOSSeed") && !(command.operation == .status && !installed && instanceID == nil) {
                        guard let target = command.target, matches(target) else { throw refuse("Specify the selected VM's exact short or full ID; no implicit selection") }
                    }
                }
            }
            switch command.operation {
            case .status, .telemetry, .select:
                break
            case .share:
                guard !isOSSeed || command.shareUpdate?.action == "list" else { throw refuse("VM0 must remain unshared") }
                if let share = command.shareUpdate, share.action != "list" {
                    guard let name = share.name else { throw WireError.invalid }
                    if share.action == "add" {
                        guard pendingShare == nil, let path = share.path, !sharedFolders().contains(where: { $0.name == name }) else { throw refuse("Another share proposal or this share name already exists") }
                        let selected = try secureShare(path)
                        pendingShare = SharedFolder(name: name, path: selected.path, writable: share.writable == true); pendingShareSession = command.session
                        return Reply(id: command.id, ok: true, message: "Share proposed; owner must approve in Lorybird before any folder is exposed", vm: managementState())
                    }
                    guard !busy, settings.extraShares?.contains(where: { $0.name == name }) == true else { throw refuse("No matching removable extra share") }
                    let old = settings.extraShares
                    settings.extraShares = (old ?? []).filter { $0.name != name }
                    do { if running { try refreshShares(session: activeAgent) }; try persistSettings() } catch { settings.extraShares = old; if running { try? refreshShares(session: activeAgent) }; throw error }
                }
            case .configure:
                guard !isOSSeed, !busy, !queuedLifecycle, vm == nil || vm?.state == .stopped, let update = command.configuration else { throw refuse("Settings can only change while guest is stopped") }
                var proposed = settings
                if let cpu = update.cpu { proposed.cpu = cpu }
                if let ram = update.memoryGiB { proposed.memoryGiB = ram }
                if let disk = update.diskGiB { guard !installed || disk == proposed.diskGiB else { throw refuse("An installed disk cannot be resized by an agent") }; proposed.diskGiB = disk }
                if let width = update.width { proposed.width = width }
                if let height = update.height { proposed.height = height }
                if let network = update.network { guard !network || settings.network else { throw refuse("Owner must enable guest NAT explicitly in the UI") }; proposed.network = network }
                try ownerConfigure(proposed)
            case .create:
                guard !installed, !busy, !queuedLifecycle, restoreImage != nil else { throw refuse("Select a local IPSW in the owner UI, and ensure the VM is not already installed") }
                if instanceID == nil { instanceID = try allocateID() }
                queuedLifecycle = true; phase = "Installation requested"; Task { queuedLifecycle = false; if managementAgent?.id == command.session { await install() } }
                return Reply(id: command.id, ok: true, message: "Install requested; poll status for actual installer progress and completion", vm: managementState())
            case .start:
                guard canStart, !queuedLifecycle else { throw refuse(isOSSeed ? "VM0 remains immutable; capture its offline snapshot and fork it" : "VM is not ready to start") }
                queuedLifecycle = true; phase = "Start requested"; Task { queuedLifecycle = false; if managementAgent?.id == command.session { await start() } }
                return Reply(id: command.id, ok: true, message: "Start requested; poll status until Running", vm: managementState())
            case .restart:
                guard !busy, vm?.canRequestStop == true else { throw refuse("Guest cannot restart gracefully") }
                restartSession = command.session; shutdown()
            case .pause:
                guard !busy, vm?.canPause == true else { throw refuse("Guest cannot pause") }; Task { await pause() }
            case .resume:
                guard !busy, vm?.canResume == true else { throw refuse("Guest cannot resume") }; Task { await resume() }
            case .stop:
                guard !busy, vm?.canRequestStop == true else { throw refuse("Guest cannot request graceful shutdown") }
                shutdown()
            case .authorizeGuest:
                guard running, !needsProvisioning else { throw refuse("Start the guest first") }
                if activeAgent == nil { allowAgent() }
                guard activeAgent != nil else { throw refuse("Guest session authorization failed") }
                return Reply(id: command.id, ok: true, message: "Guest bridge authorized; run guest helper manually, then poll its status", vm: managementState())
            case .expose:
                guard let request = command.forward else { throw WireError.invalid }; try request.validate()
                if request.action == "list" { return Reply(id: command.id, ok: true, message: routeStatus, routes: exposedRoutes) }
                guard let port = request.port else { throw WireError.invalid }
                if request.action == "remove" { localRoutes.revoke(port: port); routeStatus = "Route revoked"; return Reply(id: command.id, ok: true, message: routeStatus, routes: exposedRoutes) }
                guard running, activeAgent != nil, pendingForward == nil else { throw refuse("Start and authorize guest SSH helper; no other route request pending") }
                pendingForward = port; pendingForwardSession = command.session
                return Reply(id: command.id, ok: true, message: "Owner approval required in Lorybird menu. Poll expose list for actual route.", routes: exposedRoutes)
            case .logs:
                guard let request = command.logRequest else { throw WireError.invalid }
                let from = Date().addingTimeInterval(-Double(request.minutes * 60)), formatter = ISO8601DateFormatter()
                let selected = lifecycle.filter { $0.0 >= from }.suffix(request.limit).map { LogRow(timestamp: formatter.string(from: $0.0), process: "Lorybird", category: "lifecycle", message: $0.1) }
                return Reply(id: command.id, ok: true, message: "Host app lifecycle only; not host unified system logs", logs: LogResult(scope: "Lorybird-owned in-memory lifecycle observations only", complete: lifecycle.count < 256, entries: selected))
            case .snapshot:
                guard let request = command.snapshot else { throw WireError.invalid }
                return try snapshotRequest(request, command: command)
            default:
                throw refuse("This management credential cannot access guest input, screenshot or execution")
            }
            return Reply(id: command.id, ok: true, message: phase, vm: managementState())
        } catch { return Reply(id: command.id, ok: false, message: error.localizedDescription, vm: managementIsRemembered ? nil : managementState()) }
    }
    private struct Registered { let path: URL; let info: InstalledVM; let summary: InstanceSummary }
    private func registry() throws -> [Registered] {
        let fm = FileManager.default, instances = homeRoot.appendingPathComponent("Instances", isDirectory: true)
        var candidates = [homeRoot.appendingPathComponent("VM", isDirectory: true)]
        if fm.fileExists(atPath: instances.path) { candidates += try fm.contentsOfDirectory(at: instances, includingPropertiesForKeys: [.isDirectoryKey]).filter { UUID(uuidString: $0.lastPathComponent) != nil } }
        var result = [Registered](), aliases = Set<String>(), full = Set<UUID>()
        for path in candidates {
            let metadata = path.appendingPathComponent("installed.json")
            guard path.path == path.resolvingSymlinksInPath().path, fm.fileExists(atPath: metadata.path), let info = try? Bridge.decode(InstalledVM.self, at: metadata, max: 32768), let id = info.instanceID else { continue }
            guard path.lastPathComponent == "VM" || UUID(uuidString: path.lastPathComponent) == id else { throw WireError.invalid }
            let selected = path.path == root.path
            let summary = InstanceSummary(id: id, selected: selected, state: selected ? phase : "Stopped", cpu: info.settings.cpu, memoryGiB: info.settings.memoryGiB, diskGiB: info.settings.diskGiB)
            guard aliases.insert(summary.shortID).inserted, full.insert(id).inserted else { throw refuse("Instance registry collision: refusing ambiguous identity") }
            result.append(Registered(path: path, info: info, summary: summary))
        }
        return result
    }
    private func allocateID() throws -> UUID {
        let aliases = Set(try registry().map { $0.summary.shortID })
        for _ in 0..<32 { let id = UUID(); if !aliases.contains(String(id.uuidString.prefix(8)).lowercased()) { return id } }
        throw refuse("Could not allocate a unique short instance identity")
    }
    private func matches(_ target: String) -> Bool {
        guard let id = instanceID else { return false }
        return target.lowercased() == id.uuidString.lowercased() || target.lowercased() == String(id.uuidString.prefix(8)).lowercased()
    }
    private func select(target: String) throws {
        guard !busy, !queuedLifecycle, vm == nil || vm?.state == .stopped else { throw refuse("Stop the currently active VM before selecting another") }
        let matches = try registry().filter { target.lowercased() == $0.summary.shortID || target.lowercased() == $0.summary.id.uuidString.lowercased() }
        guard matches.count == 1, let selected = matches.first else { throw refuse("Unknown or ambiguous instance ID") }
        clearBaseVerification(); revokeAgent(); vm = nil; root = selected.path; installedInfo = selected.info; settings = selected.info.settings; instanceID = selected.summary.id; needsProvisioning = selected.info.needsProvisioning == true; installed = true; exchangePath = settings.sharePath.map { URL(fileURLWithPath: $0) }; phase = isOSSeed ? "VM0 protected — capture or fork offline" : "Ready"
        if root.lastPathComponent == "VM" {
            let path = homeRoot.appendingPathComponent("active-instance.json")
            if FileManager.default.fileExists(atPath: path.path) { try FileManager.default.removeItem(at: path) }
        } else { try JSONEncoder().encode(selected.summary.id).write(to: homeRoot.appendingPathComponent("active-instance.json"), options: .atomic) }
    }
    func confirmForceStopAll() async { guard pendingForceStop else { return }; pendingForceStop = false; restartSession = nil; await forceStop() }
    func declineForceStopAll() { pendingForceStop = false }
    private var snapshotStore: SnapshotStore { SnapshotStore(root: homeRoot.appendingPathComponent("Snapshots", isDirectory: true)) }
    private func snapshotRequest(_ request: SnapshotRequest, command: Command) throws -> Reply {
        if request.action == "list" {
            var rows = try snapshotStore.list()
            if managementIsRemembered, let policy = rememberedOwnerPolicy { rows = rows.filter { $0.sourceInstanceID.map(policy.instanceIDs.contains) == true } }
            return Reply(id: command.id, ok: true, message: "Offline snapshot manifests", vm: managementIsRemembered ? nil : managementState(), snapshots: rows)
        }
        guard !busy, !queuedLifecycle, vm == nil || vm?.state == .stopped else { throw refuse("Power off the guest before snapshot or restore") }
        let store = snapshotStore, currentRoot = root, instances = homeRoot.appendingPathComponent("Instances", isDirectory: true)
        let seed = request.action == "captureOSSeed"
        let creating = request.action == "create" || request.action == "prepareBase" || seed
        let base = request.action == "prepareBase"
        let sanitized = baseSanitizedAttestation
        let sourceID = instanceID, parentID = installedInfo?.parentSnapshotID
        if seed { guard canCaptureOSSeed else { throw refuse("Only the unbooted, unshared VM0 can be captured once") } }
        if creating { guard installed, sourceID != nil, (!isOSSeed || seed), !base || (sanitized && baseProvisionCurrent) else { throw refuse("Install the VM first; golden base requires current actual guest verification and explicit owner sanitation attestation") } }
        else { guard request.id != nil else { throw WireError.invalid } }
        baseSanitizedAttestation = false; if base { clearBaseVerification() }; busy = true; phase = creating ? "Offline snapshot requested" : "Restore into a new instance requested"
        Task { [weak self] in
            guard let self else { return }; defer { self.busy = false }
            do {
                if creating {
                    guard let sourceID else { throw WireError.invalid }
                    let name = request.name ?? (seed ? "VM0" : base ? "Golden base" : "Snapshot")
                    let result = try await Task.detached(priority: .utility) { try store.create(from: currentRoot, kind: seed ? "os-base" : base ? "base" : "snapshot", name: name, sanitized: sanitized, sourceInstanceID: sourceID, parentSnapshotID: parentID) { message in Task { @MainActor [weak self] in if self?.busy == true { self?.phase = message } } } }.value
                    if seed, var info = self.installedInfo { info.osSeedSnapshotID = result.id; try JSONEncoder().encode(info).write(to: currentRoot.appendingPathComponent("installed.json"), options: .atomic); self.installedInfo = info }
                    self.phase = "Snapshot created \(result.id.uuidString)"
                } else if let id = request.id {
                    let kind = request.action == "cloneOSSeed" ? "os-base" : request.action == "restore" ? "snapshot" : "base"
                    let newInstanceID = try self.allocateID()
                    let restored = try await Task.detached(priority: .utility) { try store.restore(snapshot: id, instances: instances, instanceID: newInstanceID, kind: kind) { message in Task { @MainActor [weak self] in if self?.busy == true { self?.phase = message } } } }.value
                    let old = try Bridge.decode(InstalledVM.self, at: restored.0.appendingPathComponent("installed.json"), max: 32768)
                    var config = old.settings; config.sharePath = nil; config.shareWritable = false; config.extraShares = []; config.network = false
                    let isBase = restored.1.kind == "base" || restored.1.kind == "os-base"
                    if restored.1.kind == "os-base" { guard old.osSeed == true, old.settings.network == false, old.settings.sharePath == nil, (old.settings.extraShares ?? []).isEmpty else { throw WireError.invalid } }
                    let identity = isBase ? VZMacMachineIdentifier().dataRepresentation : old.identifier
                    let info = InstalledVM(settings: config, hardware: old.hardware, identifier: identity, needsProvisioning: isBase || old.needsProvisioning == true, instanceID: newInstanceID, parentSnapshotID: id)
                    try JSONEncoder().encode(info).write(to: restored.0.appendingPathComponent("installed.json"), options: .atomic)
                    guard let active = UUID(uuidString: restored.0.lastPathComponent) else { throw WireError.invalid }
                    try JSONEncoder().encode(active).write(to: self.homeRoot.appendingPathComponent("active-instance.json"), options: .atomic)
                    self.clearBaseVerification(); self.root = restored.0; self.vm = nil; self.installedInfo = info; self.settings = config; self.installed = true; self.exchangePath = nil; self.needsProvisioning = info.needsProvisioning == true; self.instanceID = newInstanceID
                    self.phase = "New instance selected; previous VM preserved"
                    if request.action == "launchBase" {
                        self.busy = false; await self.start()
                    }
                }
            } catch { self.error = error.localizedDescription; self.phase = "Snapshot/restore stopped — existing VM preserved" }
        }
        return Reply(id: command.id, ok: true, message: "Offline operation accepted; poll status and snapshot list for completion. Never restores over an existing directory.", vm: managementState())
    }
    // Owner menu invokes the same registry, resource, and snapshot authorities.
    func ownerInstances() throws -> [InstanceSummary] {
        var rows = try registry().map(\.summary)
        if !installed, let id = instanceID { rows.append(InstanceSummary(id: id, selected: true, state: phase, cpu: settings.cpu, memoryGiB: settings.memoryGiB, diskGiB: settings.diskGiB)) }
        return rows
    }
    var ownerCanEdit: Bool { !busy && !queuedLifecycle && (vm == nil || vm?.state == .stopped) }
    func ownerSelect(_ id: UUID) throws { try select(target: id.uuidString) }
    func ownerPrepareBlank() throws {
        guard ownerCanEdit else { throw refuse("Power off the selected guest before preparing a new VM0") }
        let identity = try allocateID(), path = homeRoot.appendingPathComponent("Instances", isDirectory: true).appendingPathComponent(identity.uuidString, isDirectory: true)
        guard !FileManager.default.fileExists(atPath: path.path) else { throw refuse("New instance directory already exists") }
        clearBaseVerification(); revokeAgent(); vm = nil; installedInfo = nil; installed = false; instanceID = identity; root = path; settings = VMSettings(); exchangePath = nil; restoreImage = nil; needsProvisioning = false; error = nil; phase = "New blank VM0 selected — choose local IPSW"
    }
    var baseProvisionCurrent: Bool { verifiedBaseInstance == instanceID && verifiedBaseInstance != nil && (verifiedBaseAt ?? .distantPast) > Date().addingTimeInterval(-3600) }
    func clearBaseVerification() { verifiedBaseProfile = nil; verifiedBaseInstance = nil; verifiedBaseAt = nil }
    func ownerConfigure(_ value: VMSettings) throws {
        guard ownerCanEdit, !isOSSeed, !installed || value.diskGiB == settings.diskGiB else { throw refuse("Stop the VM first; installed disk size is immutable") }
        try validateResources(value, minCPU: Int(VZVirtualMachineConfiguration.minimumAllowedCPUCount), minRAM: VZVirtualMachineConfiguration.minimumAllowedMemorySize)
        let old = settings; settings = value
        do { try persistSettings() } catch { settings = old; throw error }
    }
    func ownerSnapshots() throws -> [SnapshotInfo] { try snapshotStore.list() }
    func ownerSnapshot(_ request: SnapshotRequest) throws {
        try request.validate()
        let reply = try snapshotRequest(request, command: Command(session: UUID(), operation: .snapshot, snapshot: request, target: instanceID?.uuidString))
        guard reply.ok else { throw refuse(reply.message) }
    }
    func ownerHostState() -> VMState { managementState() }
    func ownerLifecycle() -> [String] {
        let formatter = ISO8601DateFormatter()
        return lifecycle.suffix(50).map { "\(formatter.string(from: $0.0)) · \($0.1)" }
    }
    func ownerAddShare(_ name: String, path: String, writable: Bool) throws {
        guard ownerCanEdit, !isOSSeed, !name.isEmpty, name.utf8.count <= 64,
              name.utf8.allSatisfy({ (48...57).contains($0) || (65...90).contains($0) || (97...122).contains($0) || $0 == 45 || $0 == 95 }),
              !sharedFolders().contains(where: { $0.name == name }) else { throw refuse("Stop the VM first and choose an unused simple share name") }
        let selected = try secureShare(path), old = settings.extraShares
        settings.extraShares = (old ?? []) + [SharedFolder(name: name, path: selected.path, writable: writable)]
        do { try persistSettings() } catch { settings.extraShares = old; throw error }
    }
    func ownerRemoveShare(_ name: String) throws {
        guard ownerCanEdit, settings.extraShares?.contains(where: { $0.name == name }) == true else { throw refuse("Stop the VM first; only named extra shares can be removed here") }
        let old = settings.extraShares
        settings.extraShares = (old ?? []).filter { $0.name != name }
        do { try persistSettings() } catch { settings.extraShares = old; throw error }
    }
    func ownerGuest(_ operation: Command.Operation, copy: CopyRequest? = nil, logs: LogRequest? = nil, provisioning: RunRequest? = nil) async throws -> Reply {
        guard [.screenshot, .telemetry, .logs, .copy, .status, .sshInfo].contains(operation) || (operation == .run && provisioning != nil), running,
              let session = activeAgent, let id = instanceID, session.vmID == id, session.expiry > Date() else { throw refuse("Start and authorize this exact guest, then run its guest helper") }
        let command = Command(session: session.id, operation: operation, run: provisioning, copy: copy, target: id.uuidString, logRequest: logs)
        let reply = try await Task.detached(priority: .userInitiated) { try session.ownerExchange(command) }.value
        guard activeAgent?.id == session.id, instanceID == id, reply.ok else { throw refuse(reply.ok ? "Guest session changed" : reply.message) }
        return reply
    }
    func ownerRejectForward() { pendingForward = nil; pendingForwardSession = nil }
    func ownerRevokeRoute(_ port: UInt16) { localRoutes.revoke(port: port); routeStatus = "Route revoked" }
    func ownerExpose(port: UInt16, identity: URL, direct: Bool, pending: Bool) async throws -> LocalRoute {
        guard port > 0, running, let session = activeAgent, let id = instanceID,
              !pending || (pendingForward == port && pendingForwardSession == managementAgent?.id && (managementAgent?.expiry ?? .distantPast) > Date()) else { throw WireError.revoked }
        if pending { ownerRejectForward() }
        routeStatus = "Verifying guest SSH identity"
        do {
            let reply = try await ownerGuest(.sshInfo)
            guard let endpoint = reply.ssh, activeAgent?.id == session.id, instanceID == id else { throw WireError.revoked }
            let route = try await localRoutes.expose(id: id, endpoint: endpoint, port: port, expiry: session.expiry, identity: identity, direct: direct)
            guard activeAgent?.id == session.id, instanceID == id else { localRoutes.revokeAll(); throw WireError.revoked }
            routeStatus = "Ready: verified mapping/listener; HTTP service not yet checked"
            return route
        } catch { routeStatus = "Route unavailable: " + error.localizedDescription; throw error }
    }
    func ownerProvision(profile: String, operation: String) async throws -> String {
        guard ["minimal", "dev", "browser"].contains(profile), ["plan", "apply", "verify"].contains(operation), let id = instanceID else { throw WireError.invalid }
        if operation != "plan" { clearBaseVerification() }
        let request = RunRequest(argv: ["/Library/Frameworks/Python.framework/Versions/3.13/bin/python3.13", "provision/provision.py", operation, "--profile", profile, "--cache", "provision/cache"], timeoutSeconds: 120)
        let reply = try await ownerGuest(.run, provisioning: request)
        guard let result = reply.process, result.exitCode == 0, !result.timedOut, !result.cancelled, !result.truncated, instanceID == id else { throw refuse("Guest provisioning command did not complete") }
        if operation == "verify" {
            struct Verification: Decodable { let status: String; let profile: String; let manifest_sha256: String; let script_sha256: String }
            let receipt = try JSONDecoder().decode(Verification.self, from: Data(result.output.utf8))
            guard let resource = Bundle.main.resourceURL?.appendingPathComponent("Provision/provision.py"),
                  let script = try? Data(contentsOf: resource), script.count <= 100_000,
                  receipt.script_sha256 == SHA256.hash(data: script).map({ String(format: "%02x", $0) }).joined(),
                  receipt.status == "PASS", receipt.profile == profile, receipt.manifest_sha256.count == 64, receipt.manifest_sha256.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }) else { throw refuse("No valid exact provisioning verification receipt") }
            verifiedBaseProfile = profile; verifiedBaseInstance = id; verifiedBaseAt = Date()
        }
        return result.output
    }
    func ownerVerifyDeveloperTools() async throws -> String {
        guard let id = instanceID else { throw WireError.invalid }
        clearBaseVerification()
        let request = RunRequest(argv: ["/Library/Frameworks/Python.framework/Versions/3.13/bin/python3.13", "provision/verify_vm1.py"], timeoutSeconds: 120)
        let reply = try await ownerGuest(.run, provisioning: request)
        guard let result = reply.process, result.exitCode == 0, !result.timedOut, !result.cancelled, !result.truncated, instanceID == id else { throw refuse("Guest developer verification did not complete") }
        struct Verification: Decodable { let status: String; let profile: String; let script_sha256: String; let exactus_sha256: String; let observed: [String: String] }
        let receipt = try JSONDecoder().decode(Verification.self, from: Data(result.output.utf8))
        guard let resource = Bundle.main.resourceURL?.appendingPathComponent("Provision/verify_vm1.py"), let script = try? Data(contentsOf: resource), script.count <= 100_000,
              receipt.script_sha256 == SHA256.hash(data: script).map({ String(format: "%02x", $0) }).joined(),
              receipt.status == "PASS", receipt.profile == "developer-tools", receipt.exactus_sha256 == "f5dce01df691f69e4f73d3efa0285c3a2cd3946fda7905f67f2dbf897063ad37",
              receipt.observed["python"] == "Python 3.13.17", receipt.observed["exactus"] == "exactus 0.9.4", receipt.observed["node"] == "v24.24.0", receipt.observed["chromium"] == "161.0.8219.4",
              receipt.observed["smoke"] == "Clang/Git/Chromium/Exactus kwargs PASS" else { throw refuse("No valid exact developer-tools receipt") }
        verifiedBaseProfile = "developer-tools"; verifiedBaseInstance = id; verifiedBaseAt = Date()
        return result.output
    }
    /// One owner-confirmed final transition: seal guest command authority, verify exact developer tools, then request fixed guest-local ordinary shutdown.
    /// A base receipt is admitted only after the actual same VM reports Stopped; errors, timeout, force or other input cannot create one.
    func ownerVerifyAndShutdownDeveloperBase() async throws -> String {
        guard !busy, running, !ownerConsoleActive, !settings.network, !settings.shareWritable, (settings.extraShares ?? []).isEmpty,
              let id = instanceID, let machine = vm, let session = activeAgent, session.vmID == id, session.canSealForVerifiedShutdown else { throw refuse("Exact running developer VM, approved two-sided guest shutdown scope, NAT off and read-only Exchange required") }
        try session.sealForVerifiedShutdown(instance: id)
        busy = true; clearBaseVerification()
        var complete = false
        defer { busy = false; if !complete { clearBaseVerification(); revokeAgent() } }
        let proof = try await ownerVerifyDeveloperTools()
        clearBaseVerification()
        guard instanceID == id, vm === machine, running, activeAgent?.id == session.id else { throw WireError.revoked }
        try session.markVerifiedForShutdown(instance: id)
        let shutdown = Command(session: session.id, operation: .verifiedShutdown, target: id.uuidString)
        phase = "Verified base shutdown requested"
        let reply = try await Task.detached(priority: .userInitiated) { try session.ownerExchange(shutdown) }.value
        guard reply.id == shutdown.id, reply.ok, reply.message == "Guest ordinary shutdown confirmation located", instanceID == id, vm === machine else { throw refuse("Guest ordinary shutdown confirmation not verified") }
        let deadline = Date().addingTimeInterval(45)
        var finalizerReady = false
        while (machine.state != .stopped || phase != "Stopped"), Date() < deadline, instanceID == id, vm === machine, (activeAgent?.id == session.id || machine.state == .stopped) {
            if !finalizerReady { finalizerReady = session.shutdownFinalizerReady(command: shutdown.id, instance: id) }
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        guard finalizerReady, machine.state == .stopped, phase == "Stopped", instanceID == id, vm === machine else { throw refuse("Guest finalizer acknowledgement or ordinary Stopped state missing; golden base receipt withheld") }
        verifiedBaseProfile = "developer-tools"; verifiedBaseInstance = id; verifiedBaseAt = Date(); complete = true
        return proof
    }
    func attestNewInstanceCredentials() {
        guard needsProvisioning, running else { return }
        needsProvisioning = false
        do { try persistSettings() } catch { needsProvisioning = true; self.error = error.localizedDescription }
    }
    private func refreshShares(session: AgentSession?) throws {
        guard let device = vm?.directorySharingDevices.first as? VZVirtioFileSystemDevice else { throw refuse("Guest share device is unavailable.") }
        var shares = [String: VZSharedDirectory]()
        if let path = settings.sharePath { shares["Exchange"] = VZSharedDirectory(url: try secureShare(path), readOnly: !settings.shareWritable) }
        for extra in settings.extraShares ?? [] { shares[extra.name] = VZSharedDirectory(url: try secureShare(extra.path), readOnly: !extra.writable) }
        if let session, let directory = session.guestDirectory { shares["AgentBridge-\(session.id.uuidString)"] = VZSharedDirectory(url: directory, readOnly: false) }
        if let clipboardSession { shares["ClipboardBridge-\(clipboardSession.scope.session.uuidString)"] = VZSharedDirectory(url: clipboardSession.directory, readOnly: false) }
        device.share = shares.isEmpty ? nil : VZMultipleDirectoryShare(directories: shares)
    }
    func prepareClipboardSharing() throws {
        guard running, clipboardSession == nil, let id = instanceID else { throw WireError.revoked }
        let session = try ClipboardSession(root: bridgeRoot, instance: id)
        clipboardSession = session; clipboardSharing = false; clipboardFailure = nil
        do { try refreshShares(session: activeAgent ?? pendingEnrollment) }
        catch { revokeClipboardSharing(); throw error }
        Task { [weak self] in
            while let self, self.clipboardSession === session, self.running, self.instanceID == id {
                do {
                    try session.tick()
                    if self.clipboardSharing != session.active { self.clipboardSharing = session.active }
                } catch {
                    self.revokeClipboardSharing()
                    self.clipboardFailure = (instance: id, message: ClipboardFailure.label(error))
                    break
                }
                try? await Task.sleep(nanoseconds: 400_000_000)
            }
        }
    }
    func revokeClipboardSharing() {
        guard let session = clipboardSession else { return }
        session.revoke(); clipboardSession = nil; clipboardSharing = false
        if running { do { try refreshShares(session: activeAgent ?? pendingEnrollment) } catch { self.error = error.localizedDescription } }
    }
    func prepareGuestEnrollment() throws {
        guard running, ownerConsoleActive, !needsProvisioning, activeAgent == nil, pendingEnrollment == nil, let instanceID else { throw WireError.revoked }
        let session = try AgentSession(bridgeRoot: bridgeRoot, vmID: instanceID, pendingEnrollment: true)
        do { try refreshShares(session: session); pendingGuestReviewReady = false; pendingEnrollment = session }
        catch { session.revoke(); try? refreshShares(session: nil); throw error }
        Task { [weak self] in
            while let self, self.pendingEnrollment?.id == session.id, !session.enrollmentAcceptedByOwner {
                guard self.running, self.ownerConsoleActive, self.instanceID == instanceID, session.pendingEnrollmentLive() else { self.cancelGuestEnrollment(); return }
                do {
                    try session.observeEnrollment()
                    if session.enrollmentReviewDeadline != nil, !self.pendingGuestReviewReady { self.pendingGuestReviewReady = true }
                } catch { self.cancelGuestEnrollment(); self.error = "Guest enrollment receipt changed or expired; no authority granted"; return }
                try? await Task.sleep(nanoseconds: 100_000_000)
            }
        }
    }
    func guestEnrollmentAcceptance() throws -> GuestEnrollmentAcceptance {
        guard running, let pendingEnrollment, pendingEnrollment.vmID == instanceID else { throw WireError.revoked }
        return try pendingEnrollment.enrollmentAcceptance()
    }
    func activateGuestEnrollment(_ acceptance: GuestEnrollmentAcceptance, consoleReleased: Bool, ownerConfirmed: Bool) throws {
        guard running, activeAgent == nil, let session = pendingEnrollment, let id = instanceID, session.vmID == id else { throw WireError.revoked }
        do {
            try session.activateEnrollment(acceptance, currentInstance: id, consoleReleased: consoleReleased && !ownerConsoleActive, ownerConfirmed: ownerConfirmed)
            pendingGuestReviewReady = false
            Task { [weak self] in
                guard let self else { session.revoke(); return }
                let deadline = Date().addingTimeInterval(10)
                do {
                    while self.pendingEnrollment?.id == session.id, self.running, self.instanceID == id, Date() < deadline {
                        if try session.completeEnrollment() {
                            try self.recordConnection(session, name: String(id.uuidString.prefix(8)).lowercased())
                            self.pendingEnrollment = nil; self.activeAgent = session
                            try? await Task.sleep(nanoseconds: UInt64(max(0, session.expiry.timeIntervalSinceNow) * 1_000_000_000))
                            if self.activeAgent?.id == session.id { self.revokeAgent() }; return
                        }
                        try await Task.sleep(nanoseconds: 100_000_000)
                    }
                    if self.pendingEnrollment?.id == session.id { self.cancelGuestEnrollment(); self.error = "Guest helper did not acknowledge the released lease; no command connection was published" }
                } catch { if self.pendingEnrollment?.id == session.id { self.cancelGuestEnrollment(); self.error = "Guest handoff activation failed; no guest connection was published" } }
            }
        } catch { cancelGuestEnrollment(); throw error }
    }
    func cancelGuestEnrollment() {
        guard let session = pendingEnrollment else { return }
        session.revoke(); pendingGuestReviewReady = false; pendingEnrollment = nil
        if running { do { try refreshShares(session: nil) } catch { self.error = error.localizedDescription } }
    }
    func allowAgent() {
        guard running, activeAgent == nil, pendingEnrollment == nil, !needsProvisioning else { return }
        do {
            guard let instanceID else { throw refuse("Selected instance has no stable identity") }
            let session = try AgentSession(bridgeRoot: bridgeRoot, vmID: instanceID)
            do { try session.start(); try refreshShares(session: session); try recordConnection(session, name: String(instanceID.uuidString.prefix(8)).lowercased()) } catch { session.revoke(); try? refreshShares(session: nil); throw error }
            activeAgent = session
            Task { [weak self] in
                try? await Task.sleep(nanoseconds: 30 * 60 * 1_000_000_000)
                if self?.activeAgent?.id == session.id { self?.revokeAgent() }
            }
        } catch { self.error = error.localizedDescription }
    }
    func revokeAgent() {
        suspendedAgentID = nil; revokeClipboardSharing(); cancelGuestEnrollment()
        localRoutes.revokeAll(); pendingForward = nil; pendingForwardSession = nil; routeStatus = "Routes revoked"
        guard let session = activeAgent else { return }
        if let id = session.vmID { removeConnection(session, name: String(id.uuidString.prefix(8)).lowercased()) }; session.revoke(); activeAgent = nil
        if running { do { try refreshShares(session: nil) } catch { self.error = error.localizedDescription } }
    }
}
