import XCTest
@testable import Lorybird
import LorybirdProtocol

final class GuestHandoffTests: XCTestCase {
    func testPendingEnrollmentNoConnectionBeforeGuestReady() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: root) }
        let instance = UUID(), session = try AgentSession(bridgeRoot: root, vmID: instance, pendingEnrollment: true)
        defer { session.revoke() }
        let path = try XCTUnwrap(session.guestDirectory), bridge = try BridgeDirectory(url: path), offer = try XCTUnwrap(session.enrollmentOffer)
        XCTAssertFalse(FileManager.default.fileExists(atPath: session.descriptor.path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: session.endpoint.path))
        XCTAssertThrowsError(try bridge.read(Lease.self, name: "lease.json", max: 4096))
        XCTAssertThrowsError(try session.start())
        let receipt = GuestEnrollmentAcceptance(offer: offer, execution: false)
        try bridge.write(receipt, name: "accepted.json", max: 4096)
        try session.observeEnrollment()
        XCTAssertNotNil(session.enrollmentReviewDeadline)
        XCTAssertThrowsError(try session.activateEnrollment(receipt, currentInstance: instance, consoleReleased: false, ownerConfirmed: true))
        try session.activateEnrollment(receipt, currentInstance: instance, consoleReleased: true, ownerConfirmed: true)
        XCTAssertEqual(try bridge.read(Lease.self, name: "lease.json", max: 4096).session, session.id)
        XCTAssertFalse(FileManager.default.fileExists(atPath: session.descriptor.path))
        XCTAssertFalse(try session.completeEnrollment())
        XCTAssertFalse(FileManager.default.fileExists(atPath: session.endpoint.path))
        let activation = try bridge.read(GuestEnrollmentActivation.self, name: "activation.json", max: Bridge.maxRequest)
        let stale = try XCTUnwrap(GuestEnrollmentActivation(review: activation.review, activatedAt: activation.activatedAt))
        try bridge.write(GuestEnrollmentReady(activation: stale), name: "ready.json", max: Bridge.maxRequest)
        XCTAssertThrowsError(try session.completeEnrollment())
        XCTAssertFalse(FileManager.default.fileExists(atPath: session.descriptor.path))
        bridge.remove("ready.json")
        try bridge.write(GuestEnrollmentReady(activation: activation), name: "ready.json", max: Bridge.maxRequest)
        XCTAssertTrue(try session.completeEnrollment())
        XCTAssertTrue(FileManager.default.fileExists(atPath: session.descriptor.path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: session.endpoint.path))
        session.revoke()
        XCTAssertThrowsError(try session.completeEnrollment())
        XCTAssertFalse(FileManager.default.fileExists(atPath: session.descriptor.path))
        XCTAssertThrowsError(try bridge.read(Lease.self, name: "lease.json", max: 4096))
    }
    func testChangedFrozenReceiptAndReviewAreRefused() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: root) }
        let instance = UUID(), session = try AgentSession(bridgeRoot: root, vmID: instance, pendingEnrollment: true)
        defer { session.revoke() }
        let bridge = try BridgeDirectory(url: XCTUnwrap(session.guestDirectory)), offer = try XCTUnwrap(session.enrollmentOffer)
        let receipt = GuestEnrollmentAcceptance(offer: offer, execution: false)
        try bridge.write(receipt, name: "accepted.json", max: Bridge.maxRequest)
        try session.observeEnrollment()
        let first = try bridge.read(GuestEnrollmentReview.self, name: "review.json", max: Bridge.maxRequest)
        try session.observeEnrollment()
        XCTAssertEqual(try bridge.read(GuestEnrollmentReview.self, name: "review.json", max: Bridge.maxRequest), first)
        XCTAssertEqual(try session.enrollmentAcceptance(), receipt)
        let changed = GuestEnrollmentAcceptance(offer: offer, execution: true, workspace: "/guest", executables: ["/usr/bin/tool"])
        bridge.remove("accepted.json"); try bridge.write(changed, name: "accepted.json", max: Bridge.maxRequest)
        XCTAssertThrowsError(try session.observeEnrollment())
        XCTAssertThrowsError(try session.enrollmentAcceptance())
        bridge.remove("accepted.json"); try bridge.write(receipt, name: "accepted.json", max: Bridge.maxRequest)
        let forged = try XCTUnwrap(GuestEnrollmentReview(acceptance: receipt, offer: offer, observedAt: first.observedAt))
        bridge.remove("review.json"); try bridge.write(forged, name: "review.json", max: Bridge.maxRequest)
        XCTAssertThrowsError(try session.activateEnrollment(receipt, currentInstance: instance, consoleReleased: true, ownerConfirmed: true))
        XCTAssertThrowsError(try bridge.read(Lease.self, name: "lease.json", max: Bridge.maxRequest))
        XCTAssertFalse(FileManager.default.fileExists(atPath: session.descriptor.path))
        XCTAssertFalse(session.pendingEnrollmentLive())
    }
    func testExpiredOrRevokedCannotResumeAndFenceBlocksCommands() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: root) }
        let instance = UUID(), session = try AgentSession(bridgeRoot: root, vmID: instance)
        defer { session.revoke() }
        let bridge = try BridgeDirectory(url: XCTUnwrap(session.guestDirectory))
        try session.start(); try session.suspendForOwner(instance: instance)
        let first = try bridge.read(GuestConsoleFence.self, name: "owner-fence.json", max: 4096)
        XCTAssertEqual(first.session, session.id); XCTAssertEqual(first.instance, instance)
        XCTAssertFalse(session.ownerFenceAcknowledged(instance: instance))
        try bridge.write(first, name: "owner-fence-ack.json", max: 4096)
        XCTAssertTrue(session.ownerFenceAcknowledged(instance: instance))
        XCTAssertThrowsError(try session.ownerExchange(Command(session: session.id, operation: .status, target: instance.uuidString)))
        XCTAssertThrowsError(try session.resumeAfterOwner(instance: UUID()))
        try session.resumeAfterOwner(instance: instance)
        XCTAssertThrowsError(try bridge.read(GuestConsoleFence.self, name: "owner-fence.json", max: 4096))
        try session.suspendForOwner(instance: instance)
        let second = try bridge.read(GuestConsoleFence.self, name: "owner-fence.json", max: 4096)
        XCTAssertNotEqual(first.nonce, second.nonce)
        try bridge.write(first, name: "owner-fence-ack.json", max: 4096)
        XCTAssertFalse(session.ownerFenceAcknowledged(instance: instance))
        bridge.remove("owner-fence-ack.json")
        try bridge.write(second, name: "owner-fence-ack.json", max: 4096)
        XCTAssertTrue(session.ownerFenceAcknowledged(instance: instance))
        session.revoke(); XCTAssertThrowsError(try session.resumeAfterOwner(instance: instance))

    }
    func testVerifiedShutdownRequiresExactTwoSidedScopeAndSealedSequence() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: root) }
        let instance = UUID(), session = try AgentSession(bridgeRoot: root, vmID: instance, pendingEnrollment: true)
        defer { session.revoke() }
        let bridge = try BridgeDirectory(url: XCTUnwrap(session.guestDirectory)), offer = try XCTUnwrap(session.enrollmentOffer)
        XCTAssertFalse(GuestEnrollmentAcceptance(offer: offer, execution: false, allowVerifiedShutdown: true).valid(for: offer, at: Date()))
        let receipt = GuestEnrollmentAcceptance(offer: offer, execution: true, workspace: "/guest", executables: ["/usr/bin/tool"], allowVerifiedShutdown: true)
        try bridge.write(receipt, name: "accepted.json", max: 4096)
        try session.observeEnrollment()
        try session.activateEnrollment(receipt, currentInstance: instance, consoleReleased: true, ownerConfirmed: true)
        let activation = try bridge.read(GuestEnrollmentActivation.self, name: "activation.json", max: 4096)
        try bridge.write(GuestEnrollmentReady(activation: activation), name: "ready.json", max: 4096)
        XCTAssertTrue(try session.completeEnrollment())
        let shutdown = Command(session: session.id, operation: .verifiedShutdown, target: instance.uuidString)
        XCTAssertThrowsError(try session.ownerExchange(shutdown))
        XCTAssertThrowsError(try session.sealForVerifiedShutdown(instance: UUID()))
        try session.sealForVerifiedShutdown(instance: instance)
        XCTAssertFalse(session.canSealForVerifiedShutdown)
        XCTAssertThrowsError(try session.suspendForOwner(instance: instance))
        XCTAssertThrowsError(try session.ownerExchange(Command(session: session.id, operation: .status, target: instance.uuidString)))
        XCTAssertThrowsError(try session.ownerExchange(Command(session: session.id, operation: .verifiedShutdown, target: instance.uuidString)))
        XCTAssertThrowsError(try session.markVerifiedForShutdown(instance: UUID()))
        try session.markVerifiedForShutdown(instance: instance)
        XCTAssertThrowsError(try session.markVerifiedForShutdown(instance: instance))
        XCTAssertThrowsError(try session.ownerExchange(Command(session: session.id, operation: .run, run: RunRequest(argv: ["/usr/bin/tool"], timeoutSeconds: 1), target: instance.uuidString)))
        let final = Command(session: session.id, operation: .verifiedShutdown, target: instance.uuidString)
        let done = expectation(description: "synthetic guest acknowledged fixed shutdown")
        DispatchQueue.global().async {
            let name = Bridge.requestURL(root, final.id).lastPathComponent
            let until = Date().addingTimeInterval(2)
            while Date() < until {
                if (try? bridge.read(Command.self, name: name, max: Bridge.maxRequest))?.id == final.id {
                    try? bridge.write(Reply(id: final.id, ok: true, message: "Guest ordinary shutdown confirmation located"), name: Bridge.replyURL(root, final.id).lastPathComponent, max: Bridge.maxReply)
                    done.fulfill(); return
                }
                Thread.sleep(forTimeInterval: 0.02)
            }
        }
        XCTAssertTrue(try session.ownerExchange(final).ok)
        wait(for: [done], timeout: 2)
        XCTAssertFalse(session.shutdownFinalizerReady(command: final.id, instance: instance))
        let intent = VerifiedShutdownIntent(session: session.id, instance: instance, command: final.id, parentPID: 123, expiry: Date().addingTimeInterval(10))
        try bridge.write(intent, name: "shutdown-intent.json", max: 4096)
        try bridge.write(intent, name: "shutdown-claimed.json", max: 4096)
        XCTAssertThrowsError(try bridge.write(intent, name: "shutdown-claimed.json", max: 4096))
        XCTAssertFalse(session.shutdownFinalizerReady(command: final.id, instance: instance))
        try bridge.write(intent, name: "shutdown-finalizer-ready.json", max: 4096)
        XCTAssertTrue(session.shutdownFinalizerReady(command: final.id, instance: instance))
        XCTAssertFalse(session.shutdownFinalizerReady(command: UUID(), instance: instance))
        XCTAssertFalse(session.shutdownFinalizerReady(command: final.id, instance: UUID()))
        XCTAssertFalse(intent.valid(session: session.id, instance: instance, command: final.id, now: intent.expiry))
        XCTAssertThrowsError(try session.ownerExchange(Command(session: session.id, operation: .verifiedShutdown, target: instance.uuidString)))
        session.revoke()
        XCTAssertFalse(session.shutdownFinalizerReady(command: final.id, instance: instance))
    }

}
