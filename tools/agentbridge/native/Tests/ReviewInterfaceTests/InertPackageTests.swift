import Foundation
import XCTest

/// The package shows a decision. It must not be able to carry one out.
final class InertPackageTests: XCTestCase {
    private func sources() throws -> [(name: String, text: String)] {
        let root = URL(filePath: #filePath).deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent().appending(path: "Sources")
        let files = FileManager.default.enumerator(at: root, includingPropertiesForKeys: nil)?
            .compactMap { $0 as? URL }.filter { $0.pathExtension == "swift" } ?? []
        XCTAssertGreaterThanOrEqual(files.count, 9)
        return try files.map { ($0.lastPathComponent, try String(contentsOf: $0, encoding: .utf8)) }
    }

    func testOnlyInterfaceFrameworksAreImported() throws {
        let allowed: Set<String> = ["AppKit", "Foundation", "ReviewModel", "ReviewInterface"]
        for (name, text) in try sources() {
            let imports = text.split(separator: "\n").filter { $0.contains("import ") && !$0.hasPrefix("//") }
                .compactMap { $0.split(separator: " ").last.map(String.init) }
            XCTAssertTrue(allowed.isSuperset(of: imports), "\(name): \(imports)")
        }
    }

    func testNoAuthenticationProcessOrNetworkInterfaceIsUsed() throws {
        let forbidden = [
            "LAContext", "SecItem", "Process(", "NSTask", "posix_spawn", "URLSession", "URLRequest",
            "NSAppleScript", "NSXPC", "socket(", "dlopen", "NSWorkspace", "DistributedNotificationCenter"
        ]
        for (name, text) in try sources() {
            for symbol in forbidden { XCTAssertFalse(text.contains(symbol), "\(name) uses \(symbol)") }
        }
    }

    func testOnlySyntheticFixturesCreateAVerifiedChannel() throws {
        let creators = try sources().filter { $0.text.contains("VerifiedChannel(") }.map(\.name)
        XCTAssertEqual(creators, ["SyntheticReview.swift"])
    }
}
