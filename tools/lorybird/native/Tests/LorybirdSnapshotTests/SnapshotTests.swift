import Foundation
import XCTest
@testable import Lorybird
import LorybirdProtocol

final class SnapshotTests: XCTestCase {
    func testOSSeedImmutableSnapshotAndExactKindRestore() throws {
        let parent = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString).resolvingSymlinksInPath()
        let source = parent.appendingPathComponent("Source"), snapshots = parent.appendingPathComponent("Snapshots"), instances = parent.appendingPathComponent("Instances")
        try FileManager.default.createDirectory(at: source, withIntermediateDirectories: true)
        defer {
            for path in (try? FileManager.default.contentsOfDirectory(at: snapshots, includingPropertiesForKeys: nil)) ?? [] {
                try? FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: path.path)
            }
            try? FileManager.default.removeItem(at: parent)
        }
        let files = ["Disk.img", "AuxiliaryStorage", "installed.json"]
        for file in files { try Data(file.utf8).write(to: source.appendingPathComponent(file)) }
        let store = SnapshotStore(root: snapshots), sourceID = UUID(), previous = UUID()
        let info = try store.create(from: source, kind: "os-base", name: "VM0", sanitized: false, sourceInstanceID: sourceID, parentSnapshotID: previous) { _ in }
        XCTAssertEqual(try store.list().first?.sourceInstanceID, sourceID)
        XCTAssertEqual(try store.list().first?.parentSnapshotID, previous)
        let frozen = snapshots.appendingPathComponent(info.id.uuidString)
        for file in files {
            let path = frozen.appendingPathComponent(file).path
            XCTAssertEqual((try FileManager.default.attributesOfItem(atPath: path)[.posixPermissions] as? NSNumber)?.intValue, 0o400)
        }
        XCTAssertThrowsError(try store.restore(snapshot: info.id, instances: instances, instanceID: UUID(), kind: "snapshot") { _ in })
        XCTAssertThrowsError(try store.restore(snapshot: info.id, instances: instances, instanceID: UUID(), kind: "base") { _ in })
        let forkID = UUID()
        let restored = try store.restore(snapshot: info.id, instances: instances, instanceID: forkID, kind: "os-base") { _ in }
        XCTAssertEqual(restored.0.lastPathComponent, forkID.uuidString)
        XCTAssertEqual(restored.1.id, info.id)
        XCTAssertThrowsError(try store.restore(snapshot: info.id, instances: instances, instanceID: forkID, kind: "os-base") { _ in })
        try Data("changed".utf8).write(to: restored.0.appendingPathComponent("Disk.img"))
        XCTAssertEqual(try Data(contentsOf: frozen.appendingPathComponent("Disk.img")), Data("Disk.img".utf8))
        XCTAssertEqual(try Data(contentsOf: source.appendingPathComponent("Disk.img")), Data("Disk.img".utf8))
        try FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: frozen.path)
        XCTAssertTrue(try store.list().isEmpty)
        XCTAssertThrowsError(try store.restore(snapshot: info.id, instances: instances, instanceID: UUID(), kind: "os-base") { _ in })
    }
}
