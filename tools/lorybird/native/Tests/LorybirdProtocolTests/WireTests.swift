import XCTest
@testable import LorybirdProtocol

final class WireTests: XCTestCase {
    func testCommandConstraints() throws {
        let session = UUID()
        XCTAssertNoThrow(try Command(session: session, operation: .click, x: 0.3, y: 1).validate())
        XCTAssertThrowsError(try Command(session: session, operation: .click, x: -0.1, y: 0).validate())
        XCTAssertThrowsError(try Command(session: session, operation: .key, key: 128).validate())
        XCTAssertThrowsError(try Command(session: session, operation: .status, text: "bad").validate())
    }
    func testClipboardTextBoundaryAndTarget() throws {
        let session = UUID(), target = UUID().uuidString
        XCTAssertNoThrow(try Command(session: session, operation: .clipboardWrite, text: String(repeating: "é", count: 2048), target: target).validate())
        XCTAssertThrowsError(try Command(session: session, operation: .clipboardWrite, text: String(repeating: "é", count: 2049), target: target).validate())
        XCTAssertThrowsError(try Command(session: session, operation: .clipboardWrite, text: "marker", target: "../other").validate())
        XCTAssertThrowsError(try Command(session: session, operation: .clipboardRead, text: "marker", target: target).validate())
        XCTAssertThrowsError(try Command(session: session, operation: .clipboardWrite, target: target).validate())
    }
    func testCopyAndRunConstraints() throws {
        let session = UUID()
        XCTAssertNoThrow(try CopyRequest(source: "Falcon.app", destination: "Build/Falcon.app", timeoutSeconds: 120, direction: "push").validate())
        XCTAssertThrowsError(try CopyRequest(source: "../private", destination: "file").validate())
        XCTAssertThrowsError(try CopyRequest(source: "file", destination: "/tmp/out").validate())
        XCTAssertThrowsError(try Command(session: session, operation: .run).validate())
        XCTAssertNoThrow(try Command(session: session, operation: .run, run: RunRequest(argv: ["/usr/bin/open", "Falcon.app"], timeoutSeconds: 30)).validate())
        XCTAssertThrowsError(try Command(session: session, operation: .run, run: RunRequest(argv: ["open", "Falcon.app"], timeoutSeconds: 30)).validate())
    }
    func testOSSeedSnapshotOperationsAndLineage() throws {
        let source = UUID(), parent = UUID()
        XCTAssertNoThrow(try SnapshotRequest(action: "captureOSSeed", name: "VM0").validate())
        XCTAssertThrowsError(try SnapshotRequest(action: "captureOSSeed", id: source).validate())
        XCTAssertNoThrow(try SnapshotRequest(action: "cloneOSSeed", id: parent).validate())
        XCTAssertThrowsError(try SnapshotRequest(action: "cloneOSSeed").validate())
        let info = SnapshotInfo(id: UUID(), kind: "os-base", name: "VM0", createdAt: Date(), sourceInstanceID: source, parentSnapshotID: parent)
        let decoded = try JSONDecoder().decode(SnapshotInfo.self, from: JSONEncoder().encode(info))
        XCTAssertEqual(decoded.sourceInstanceID, source); XCTAssertEqual(decoded.parentSnapshotID, parent)
    }
    func testPinnedDirectoryRefusesSymlinkAndOverwrite() throws {
        let base = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: base, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: base) }
        let original = base.appendingPathComponent("session"), moved = base.appendingPathComponent("moved")
        try FileManager.default.createDirectory(at: original, withIntermediateDirectories: false)
        let directory = try BridgeDirectory(url: original)
        let lease = Lease(session: UUID(), expiry: Date().addingTimeInterval(30))
        try directory.write(lease, name: "lease.json", max: 4096)
        XCTAssertThrowsError(try directory.write(lease, name: "lease.json", max: 4096))
        XCTAssertThrowsError(try directory.write(lease, name: "../escape", max: 4096))
        try FileManager.default.moveItem(at: original, to: moved)
        try FileManager.default.createSymbolicLink(at: original, withDestinationURL: base)
        XCTAssertEqual(try directory.read(Lease.self, name: "lease.json", max: 4096).session, lease.session)
        try directory.write(lease, name: "second.json", max: 4096)
        XCTAssertTrue(FileManager.default.fileExists(atPath: moved.appendingPathComponent("second.json").path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: base.appendingPathComponent("second.json").path))
    }
}
