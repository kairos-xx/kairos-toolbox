// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "AgentBridgeReview",
    platforms: [.macOS(.v14)],
    products: [
        .library(name: "AgentBridgeReview", targets: ["ReviewModel", "ReviewInterface"]),
        .executable(name: "ReviewPreview", targets: ["ReviewPreview"])
    ],
    targets: [
        .target(name: "ReviewModel"),
        .target(name: "ReviewInterface", dependencies: ["ReviewModel"]),
        .executableTarget(name: "ReviewPreview", dependencies: ["ReviewModel", "ReviewInterface"]),
        .testTarget(name: "ReviewModelTests", dependencies: ["ReviewModel"]),
        .testTarget(name: "ReviewInterfaceTests", dependencies: ["ReviewModel", "ReviewInterface"])
    ]
)
