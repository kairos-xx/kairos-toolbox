// swift-tools-version: 6.0
import PackageDescription
let package = Package(
    name: "Lorybird",
    platforms: [.macOS(.v14)],
    products: [
        .executable(name: "Lorybird", targets: ["Lorybird"]),
        .executable(name: "LorybirdGuest", targets: ["LorybirdGuest"])
    ],
    targets: [
        .target(name: "LorybirdProtocol"),
        .executableTarget(name: "Lorybird", dependencies: ["LorybirdProtocol"]),
        .executableTarget(name: "LorybirdGuest", dependencies: ["LorybirdProtocol"]),
        .testTarget(name: "LorybirdProtocolTests", dependencies: ["LorybirdProtocol"]),
        .testTarget(name: "LorybirdSnapshotTests", dependencies: ["Lorybird", "LorybirdProtocol"])
    ],
    swiftLanguageModes: [.v5]
)
