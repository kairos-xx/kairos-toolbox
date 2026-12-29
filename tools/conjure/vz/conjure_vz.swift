// Conjure's Apple Silicon macOS guest driver (Virtualization.framework).
//
// Commands, each reporting one JSON object per line on stdout:
//   conjure-vz probe   --ipsw FILE
//   conjure-vz install --ipsw FILE --bundle DIR [--cpus N] [--memory-gib N]
//                      [--disk-gib N]
// Exit status is zero only when the command completed.

import Foundation
import Virtualization

struct Failure: Error, CustomStringConvertible {
    let description: String
}

func emit(_ event: [String: Any]) {
    guard let data = try? JSONSerialization.data(
        withJSONObject: event, options: [.sortedKeys]
    ) else { return }
    FileHandle.standardOutput.write(data + Data("\n".utf8))
}

func fail(_ message: String) -> Never {
    emit(["event": "error", "message": message])
    exit(1)
}

func options() -> [String: String] {
    var result: [String: String] = [:]
    var iterator = CommandLine.arguments.dropFirst(2).makeIterator()
    while let key = iterator.next() {
        guard key.hasPrefix("--"), let value = iterator.next() else {
            fail("expected --name value pairs, got \(key)")
        }
        result[String(key.dropFirst(2))] = value
    }
    return result
}

func require(_ values: [String: String], _ name: String) -> String {
    guard let value = values[name] else { fail("missing --\(name)") }
    return value
}

func loadImage(path: String) -> VZMacOSRestoreImage {
    let done = DispatchSemaphore(value: 0)
    var loaded: Result<VZMacOSRestoreImage, Error>?
    VZMacOSRestoreImage.load(from: URL(fileURLWithPath: path)) { result in
        loaded = result
        done.signal()
    }
    done.wait()
    switch loaded {
    case .success(let image): return image
    case .failure(let error): fail("restore image failed to load: \(error)")
    case .none: fail("restore image did not load")
    }
}

func probe(_ values: [String: String]) {
    let image = loadImage(path: require(values, "ipsw"))
    guard let configuration = image.mostFeaturefulSupportedConfiguration else {
        fail("this host cannot run the restore image")
    }
    let version = image.operatingSystemVersion
    emit([
        "event": "probe",
        "build": image.buildVersion,
        "os": "\(version.majorVersion).\(version.minorVersion).\(version.patchVersion)",
        "min_cpus": configuration.minimumSupportedCPUCount,
        "min_memory": configuration.minimumSupportedMemorySize,
    ])
}

func machineConfiguration(
    bundle: URL,
    hardwareModel: VZMacHardwareModel,
    identifier: VZMacMachineIdentifier,
    auxiliary: VZMacAuxiliaryStorage,
    cpus: Int,
    memoryBytes: UInt64
) throws -> VZVirtualMachineConfiguration {
    let configuration = VZVirtualMachineConfiguration()
    let platform = VZMacPlatformConfiguration()
    platform.hardwareModel = hardwareModel
    platform.machineIdentifier = identifier
    platform.auxiliaryStorage = auxiliary
    configuration.platform = platform
    configuration.bootLoader = VZMacOSBootLoader()
    configuration.cpuCount = cpus
    configuration.memorySize = memoryBytes

    let graphics = VZMacGraphicsDeviceConfiguration()
    graphics.displays = [
        VZMacGraphicsDisplayConfiguration(
            widthInPixels: 1920, heightInPixels: 1200, pixelsPerInch: 144
        )
    ]
    configuration.graphicsDevices = [graphics]

    let disk = try VZDiskImageStorageDeviceAttachment(
        url: bundle.appendingPathComponent("disk.img"), readOnly: false
    )
    configuration.storageDevices = [VZVirtioBlockDeviceConfiguration(attachment: disk)]

    let network = VZVirtioNetworkDeviceConfiguration()
    network.attachment = VZNATNetworkDeviceAttachment()
    configuration.networkDevices = [network]

    configuration.keyboards = [VZMacKeyboardConfiguration()]
    configuration.pointingDevices = [VZMacTrackpadConfiguration()]
    try configuration.validate()
    return configuration
}

func install(_ values: [String: String]) {
    let image = loadImage(path: require(values, "ipsw"))
    let bundle = URL(fileURLWithPath: require(values, "bundle"))
    guard let supported = image.mostFeaturefulSupportedConfiguration else {
        fail("this host cannot run the restore image")
    }
    let cpus = max(
        Int(values["cpus"] ?? "4") ?? 4, supported.minimumSupportedCPUCount
    )
    let memory = max(
        UInt64(values["memory-gib"] ?? "8").map { $0 * 1024 * 1024 * 1024 } ?? 0,
        supported.minimumSupportedMemorySize
    )
    let diskBytes = (UInt64(values["disk-gib"] ?? "80") ?? 80) * 1024 * 1024 * 1024

    do {
        try FileManager.default.createDirectory(
            at: bundle, withIntermediateDirectories: true
        )
        let diskURL = bundle.appendingPathComponent("disk.img")
        guard FileManager.default.createFile(atPath: diskURL.path, contents: nil) else {
            throw Failure(description: "cannot create \(diskURL.path)")
        }
        let handle = try FileHandle(forWritingTo: diskURL)
        try handle.truncate(atOffset: diskBytes)
        try handle.close()

        let hardwareModel = supported.hardwareModel
        let identifier = VZMacMachineIdentifier()
        try hardwareModel.dataRepresentation.write(
            to: bundle.appendingPathComponent("hardware-model.bin")
        )
        try identifier.dataRepresentation.write(
            to: bundle.appendingPathComponent("machine-identifier.bin")
        )
        let auxiliary = try VZMacAuxiliaryStorage(
            creatingStorageAt: bundle.appendingPathComponent("auxiliary.img"),
            hardwareModel: hardwareModel,
            options: [.allowOverwrite]
        )
        let configuration = try machineConfiguration(
            bundle: bundle, hardwareModel: hardwareModel, identifier: identifier,
            auxiliary: auxiliary, cpus: cpus, memoryBytes: memory
        )
        runInstaller(configuration: configuration, ipsw: image.url)
    } catch {
        fail("install setup failed: \(error)")
    }
}

func runInstaller(configuration: VZVirtualMachineConfiguration, ipsw: URL) {
    DispatchQueue.main.async {
        let machine = VZVirtualMachine(configuration: configuration)
        let installer = VZMacOSInstaller(virtualMachine: machine, restoringFromImageAt: ipsw)
        var last = -1
        let observation = installer.progress.observe(\.fractionCompleted) { progress, _ in
            let percent = Int(progress.fractionCompleted * 100)
            if percent != last {
                last = percent
                emit(["event": "progress", "percent": percent])
            }
        }
        installer.install { result in
            observation.invalidate()
            switch result {
            case .success:
                emit(["event": "installed"])
                exit(0)
            case .failure(let error):
                fail("installation failed: \(error)")
            }
        }
    }
    dispatchMain()
}

guard CommandLine.arguments.count >= 2 else { fail("usage: conjure-vz probe|install ...") }
let values = options()
switch CommandLine.arguments[1] {
case "probe": probe(values)
case "install": install(values)
default: fail("unknown command \(CommandLine.arguments[1])")
}
