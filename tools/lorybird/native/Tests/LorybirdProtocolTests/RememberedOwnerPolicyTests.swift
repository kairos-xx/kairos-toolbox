import XCTest
@testable import LorybirdProtocol

final class RememberedOwnerPolicyTests: XCTestCase {
    func testExactIdentityAndScope() {
        let vm = UUID(), different = UUID(), session = UUID(), policy = RememberedOwnerPolicy(uid: 501, appIdentity: "test:hash", instanceIDs: [vm], autoConsoleIDs: [vm])
        XCTAssertTrue(policy.valid(uid: 501, appIdentity: "test:hash")); XCTAssertFalse(policy.valid(uid: 502, appIdentity: "test:hash")); XCTAssertFalse(policy.valid(uid: 501, appIdentity: "test:new"))
        XCTAssertTrue(policy.autoConsole(instance: vm)); XCTAssertFalse(policy.autoConsole(instance: different))
        XCTAssertTrue(policy.allows(command: Command(session: session, operation: .status, target: vm.uuidString), current: vm, ownerInput: true))
        XCTAssertFalse(policy.allows(command: Command(session: session, operation: .stop, target: vm.uuidString), current: vm, ownerInput: true))
        XCTAssertTrue(policy.allows(command: Command(session: session, operation: .stop, target: vm.uuidString), current: vm, ownerInput: false))
        XCTAssertFalse(policy.allows(command: Command(session: session, operation: .start, target: different.uuidString), current: vm, ownerInput: false))
        for operation in [Command.Operation.forceStopAll, .stopAll, .create, .configure, .share, .authorizeGuest, .run, .expose, .clipboardRead, .clipboardWrite] {
            XCTAssertFalse(policy.allows(command: Command(session: session, operation: operation, target: vm.uuidString), current: vm, ownerInput: false))
        }
        XCTAssertTrue(policy.allows(command: Command(session: session, operation: .snapshot, snapshot: SnapshotRequest(action: "create"), target: vm.uuidString), current: vm, ownerInput: false))
        XCTAssertFalse(policy.allows(command: Command(session: session, operation: .snapshot, snapshot: SnapshotRequest(action: "prepareBase"), target: vm.uuidString), current: vm, ownerInput: false))
    }
}
