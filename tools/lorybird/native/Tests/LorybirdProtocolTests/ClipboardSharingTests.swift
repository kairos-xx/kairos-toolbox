import CryptoKit
import Darwin

import XCTest
@testable import LorybirdProtocol

final class ClipboardSharingTests: XCTestCase {
    func testBothConsentsAndExpiry() {
        let now = Date(), scope = ClipboardScope(instance: UUID(), session: UUID(), nonce: UUID(), expiry: Date().addingTimeInterval(60))
        var state = ClipboardSharingPolicy()
        XCTAssertFalse(state.activate(scope, ownerAccepted: true, guestAccepted: false, baseline: 5, now: now))
        XCTAssertFalse(state.activate(scope, ownerAccepted: false, guestAccepted: true, baseline: 5, now: now))
        XCTAssertFalse(state.activate(scope, ownerAccepted: true, guestAccepted: true, baseline: 5, now: now.addingTimeInterval(61)))
        XCTAssertTrue(state.activate(scope, ownerAccepted: true, guestAccepted: true, baseline: 5, now: now))
        XCTAssertFalse(state.observeLocal(5, now: now)) // Initial existing value must not be sent.
        XCTAssertTrue(state.observeLocal(6, now: now))
        state.revoke(); XCTAssertFalse(state.enabled); XCTAssertFalse(state.observeLocal(7, now: now))
    }
    func testExactScopeConflictEchoAndLimit() {
        let now = Date(), scope = ClipboardScope(instance: UUID(), session: UUID(), nonce: UUID(), expiry: Date().addingTimeInterval(60))
        var state = ClipboardSharingPolicy()
        XCTAssertTrue(state.activate(scope, ownerAccepted: true, guestAccepted: true, baseline: 10, now: now))
        let marker = ClipboardTransfer(scope: scope, sourceGeneration: 2, destinationGeneration: 10, text: "synthetic marker")
        XCTAssertEqual(state.admit(marker, actualLocal: 11, now: now), .conflict)
        XCTAssertEqual(state.admit(marker, actualLocal: 10, now: now), .apply)
        XCTAssertTrue(state.recordApplied(marker, actualLocalBefore: 10, newLocal: 11, now: now))
        XCTAssertFalse(state.observeLocal(11, now: now)) // No echo.
        XCTAssertTrue(state.observeLocal(12, now: now))
        XCTAssertEqual(state.admit(marker, actualLocal: 12, now: now), .reject) // Replay.
        let tooLong = ClipboardTransfer(scope: scope, sourceGeneration: 3, destinationGeneration: 12, text: String(repeating: "é", count: 2049))
        XCTAssertEqual(state.admit(tooLong, actualLocal: 12, now: now), .reject)
        let wrong = ClipboardScope(instance: UUID(), session: scope.session, nonce: scope.nonce, expiry: scope.expiry)
        XCTAssertEqual(state.admit(ClipboardTransfer(scope: wrong, sourceGeneration: 4, destinationGeneration: 12, text: "marker"), actualLocal: 12, now: now), .reject)
        state.revoke(); XCTAssertEqual(state.admit(marker, actualLocal: 12, now: now), .reject)
    }
}

extension ClipboardSharingTests {
    func testEphemeralEncryptionAndScopeBinding() throws {
        let scope = ClipboardScope(instance: UUID(), session: UUID(), nonce: UUID(), expiry: Date().addingTimeInterval(60))
        let a = Curve25519.KeyAgreement.PrivateKey(), b = Curve25519.KeyAgreement.PrivateKey()
        let ak = try ClipboardKeyAgreement.key(privateKey: a, peer: b.publicKey.rawRepresentation, scope: scope)
        let bk = try ClipboardKeyAgreement.key(privateKey: b, peer: a.publicKey.rawRepresentation, scope: scope)
        let marker = ClipboardTransfer(scope: scope, sourceGeneration: 3, destinationGeneration: 2, text: "SYNTHETIC_CLIPBOARD_MARKER")
        let envelope = try ClipboardCiphertext(transfer: marker, side: .host, sequence: 1, key: ak)
        XCTAssertEqual(try envelope.open(key: bk), marker)
        XCTAssertFalse(String(decoding: try JSONEncoder().encode(envelope), as: UTF8.self).contains(marker.text))
        XCTAssertThrowsError(try envelope.open(key: SymmetricKey(size: .bits256)))
    }
}

extension ClipboardSharingTests {
    func testAuthenticatedHeartbeatUsesLocalMonotonicLiveness() throws {
        let scope = ClipboardScope(instance: UUID(), session: UUID(), nonce: UUID(), expiry: Date().addingTimeInterval(60))
        let key = SymmetricKey(size: .bits256)
        var state = ClipboardHeartbeatState()
        let first = try ClipboardCounter(scope: scope, side: .guest, sequence: 1, generation: 7, seenRemote: 0, key: key)
        XCTAssertFalse(state.ready)
        XCTAssertTrue(state.observe(first, scope: scope, side: .guest, key: key, elapsed: .seconds(1)))
        XCTAssertTrue(state.ready)
        XCTAssertFalse(state.observe(first, scope: scope, side: .guest, key: key, elapsed: .seconds(7)))
        XCTAssertTrue(state.live(elapsed: .seconds(8)))
        let next = try ClipboardCounter(scope: scope, side: .guest, sequence: 2, generation: 7, seenRemote: 0, key: key)
        let otherScope = ClipboardScope(instance: UUID(), session: scope.session, nonce: scope.nonce, expiry: scope.expiry)
        XCTAssertFalse(state.observe(next, scope: otherScope, side: .guest, key: key, elapsed: .seconds(7)))
        XCTAssertFalse(state.observe(next, scope: scope, side: .host, key: key, elapsed: .seconds(7)))
        XCTAssertFalse(state.observe(next, scope: scope, side: .guest, key: SymmetricKey(size: .bits256), elapsed: .seconds(7)))
        XCTAssertTrue(state.observe(next, scope: scope, side: .guest, key: key, elapsed: .seconds(8)))
        XCTAssertTrue(state.live(elapsed: .seconds(16)))
        XCTAssertFalse(state.live(elapsed: .seconds(17)))
        XCTAssertFalse(state.observe(first, scope: scope, side: .guest, key: key, elapsed: .seconds(17)))
        let late = try ClipboardCounter(scope: scope, side: .guest, sequence: 3, generation: 7, seenRemote: 0, key: key)
        XCTAssertFalse(state.observe(late, scope: scope, side: .guest, key: key, elapsed: .seconds(17)), "Timed-out peer cannot revive without new enrollment")
    }

    func testCounterTamperingCannotRefreshHeartbeat() throws {
        let scope = ClipboardScope(instance: UUID(), session: UUID(), nonce: UUID(), expiry: Date().addingTimeInterval(60))
        let key = SymmetricKey(size: .bits256), original = try ClipboardCounter(scope: scope, side: .host, sequence: 1, generation: 9, seenRemote: 0, key: key)
        var fields = try XCTUnwrap(JSONSerialization.jsonObject(with: JSONEncoder().encode(original)) as? [String: Any])
        fields["generation"] = 99
        let changed = try JSONDecoder().decode(ClipboardCounter.self, from: JSONSerialization.data(withJSONObject: fields))
        XCTAssertFalse(changed.valid(scope: scope, side: .host, key: key))
    }

    func testPreReadinessGenerationConsumesBaselineWithoutRequestingText() {
        let now = Date(), scope = ClipboardScope(instance: UUID(), session: UUID(), nonce: UUID(), expiry: Date().addingTimeInterval(60))
        var state = ClipboardSharingPolicy()
        XCTAssertTrue(state.activate(scope, ownerAccepted: true, guestAccepted: true, baseline: 5, now: now))
        XCTAssertFalse(state.observeLocal(6, now: now, peerReady: false))
        XCTAssertFalse(state.observeLocal(6, now: now, peerReady: true))
        XCTAssertTrue(state.observeLocal(7, now: now, peerReady: true))
        state.revoke()
        XCTAssertFalse(state.observeLocal(8, now: now, peerReady: true))
    }

    func testImmutableMailboxDoesNotRelaxGenericWriteOrFollowLinks() throws {
        let base = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: base, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: base) }
        let root = base.appendingPathComponent("bridge")
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        let outside = base.appendingPathComponent("outside")
        let sentinel = Data("synthetic untouched".utf8)
        try sentinel.write(to: outside)
        try FileManager.default.createSymbolicLink(at: root.appendingPathComponent("guest-counter-1.json"), withDestinationURL: outside)
        let bridge = try BridgeDirectory(url: root)
        let scope = ClipboardScope(instance: UUID(), session: UUID(), nonce: UUID(), expiry: Date().addingTimeInterval(60))
        let key = SymmetricKey(size: .bits256)
        let first = try ClipboardCounter(scope: scope, side: .guest, sequence: 1, generation: 7, seenRemote: 0, key: key)
        let next = try ClipboardCounter(scope: scope, side: .guest, sequence: 2, generation: 8, seenRemote: 0, transferSequence: 2, key: key)
        XCTAssertThrowsError(try bridge.writeClipboardCounter(first, side: .guest))
        try bridge.writeClipboardCounter(next, side: .guest)
        XCTAssertEqual(try Data(contentsOf: outside), sentinel)
        let outcomes = bridge.readClipboardCounters(side: .guest, after: 0)
        guard case .received(let read)? = outcomes.first else { return XCTFail("Missing newest immutable counter") }
        XCTAssertEqual(read.sequence, 2)
        XCTAssertThrowsError(try bridge.writeClipboardCounter(next, side: .host))
        XCTAssertThrowsError(try bridge.writeClipboardCounter(next, side: .guest))
        XCTAssertThrowsError(try bridge.write(next, name: "guest-counter-2.json", max: 4096))
        let marker = ClipboardTransfer(scope: scope, sourceGeneration: 8, destinationGeneration: 4, text: "SYNTHETIC_CLIPBOARD_MARKER")
        let envelope = try ClipboardCiphertext(transfer: marker, side: .guest, sequence: 2, key: key)
        try bridge.writeClipboardCiphertext(envelope, side: .guest, sequence: 2)
        XCTAssertThrowsError(try bridge.writeClipboardCiphertext(envelope, side: .guest, sequence: 2))
        XCTAssertThrowsError(try bridge.writeClipboardCiphertext(envelope, side: .guest, sequence: 3))
        XCTAssertEqual(try bridge.readClipboardCiphertext(side: .guest, sequence: read.transferSequence).open(key: key), marker)
        bridge.removeClipboardSlots(side: .guest)
        XCTAssertEqual(try Data(contentsOf: outside), sentinel)
        XCTAssertFalse(FileManager.default.fileExists(atPath: root.appendingPathComponent("guest-counter-2.json").path))
    }

}


extension ClipboardSharingTests {
    func testHeartbeatDiagnosticDistinguishesReadAndAdmissionOutcomes() throws {
        let scope = ClipboardScope(instance: UUID(), session: UUID(), nonce: UUID(), expiry: Date().addingTimeInterval(60))
        let key = SymmetricKey(size: .bits256)
        var state = ClipboardHeartbeatState(), diagnostics = ClipboardHeartbeatDiagnostics()
        let counter = try ClipboardCounter(scope: scope, side: .guest, sequence: 1, generation: 0, seenRemote: 0, key: key)
        diagnostics.tick(.seconds(1))
        XCTAssertNotNil(diagnostics.observe(.received(counter), heartbeat: &state, scope: scope, side: .guest, key: key, elapsed: .seconds(1)))
        diagnostics.tick(.seconds(3))
        for outcome in [ClipboardCounterRead.missing, .io, .invalid, .decode, .received(counter)] {
            XCTAssertNil(diagnostics.observe(outcome, heartbeat: &state, scope: scope, side: .guest, key: key, elapsed: .seconds(3)))
        }
        XCTAssertNil(diagnostics.observe(.received(counter), heartbeat: &state, scope: scope, side: .host, key: key, elapsed: .seconds(3)))
        diagnostics.tick(.seconds(10))
        XCTAssertFalse(state.live(elapsed: .seconds(10)))
        XCTAssertEqual(diagnostics.summary(local: 9, remote: state.sequence, elapsed: .seconds(10)), "local=9 remote=1 fresh=1 duplicate=1 missing=1 io=1 invalid=1 decode=1 rejected=1 ageMS=9000 maxGapMS=7000")
    }

    func testSyntheticHeartbeatOnlyUsesSeparatePinnedReadersAndWriters() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: root) }
        let host = try BridgeDirectory(url: root), guest = try BridgeDirectory(url: root)
        let scope = ClipboardScope(instance: UUID(), session: UUID(), nonce: UUID(), expiry: Date().addingTimeInterval(60))
        let key = SymmetricKey(size: .bits256)
        var hs = ClipboardHeartbeatState(), gs = ClipboardHeartbeatState()
        var hd = ClipboardHeartbeatDiagnostics(), gd = ClipboardHeartbeatDiagnostics()
        if case .missing? = host.readClipboardCounters(side: .guest, after: 0).first {} else { XCTFail("Expected missing") }
        try Data("{}".utf8).write(to: root.appendingPathComponent("guest-counter-1.json"))
        if case .decode? = host.readClipboardCounters(side: .guest, after: 0).first {} else { XCTFail("Expected malformed counter") }
        host.removeClipboardSlots(side: .guest)
        for sequence in 1...20 {
            let elapsed = Duration.seconds(sequence)
            hd.tick(elapsed); gd.tick(elapsed)
            try host.writeClipboardCounter(ClipboardCounter(scope: scope, side: .host, sequence: UInt64(sequence), generation: 0, seenRemote: 0, key: key), side: .host)
            try guest.writeClipboardCounter(ClipboardCounter(scope: scope, side: .guest, sequence: UInt64(sequence), generation: 0, seenRemote: 0, key: key), side: .guest)
            let hostReading = try XCTUnwrap(host.readClipboardCounters(side: .guest, after: hs.sequence).first)
            let guestReading = try XCTUnwrap(guest.readClipboardCounters(side: .host, after: gs.sequence).first)
            XCTAssertNotNil(hd.observe(hostReading, heartbeat: &hs, scope: scope, side: .guest, key: key, elapsed: elapsed))
            XCTAssertNotNil(gd.observe(guestReading, heartbeat: &gs, scope: scope, side: .host, key: key, elapsed: elapsed))
        }
        XCTAssertEqual(hs.sequence, 20); XCTAssertEqual(gs.sequence, 20)
    }
}


extension ClipboardSharingTests {
    func testReplacedInodeHasZeroLinksButImmutableSuccessorRemainsRegular() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: root) }
        let fixed = root.appendingPathComponent("fixed"), replacement = root.appendingPathComponent("replacement")
        try Data("old synthetic".utf8).write(to: fixed)
        let stale = Darwin.open(fixed.path, O_RDONLY | O_NOFOLLOW)
        XCTAssertGreaterThanOrEqual(stale, 0); guard stale >= 0 else { return }
        defer { close(stale) }
        var before = stat(), after = stat()
        XCTAssertEqual(fstat(stale, &before), 0); XCTAssertEqual(before.st_nlink, 1)
        try Data("new synthetic".utf8).write(to: replacement)
        XCTAssertEqual(rename(replacement.path, fixed.path), 0)
        XCTAssertEqual(fstat(stale, &after), 0); XCTAssertEqual(after.st_nlink, 0)
        let scope = ClipboardScope(instance: UUID(), session: UUID(), nonce: UUID(), expiry: Date().addingTimeInterval(60))
        let key = SymmetricKey(size: .bits256), writer = try BridgeDirectory(url: root), reader = try BridgeDirectory(url: root)
        try writer.writeClipboardCounter(ClipboardCounter(scope: scope, side: .host, sequence: 1, generation: 0, seenRemote: 0, key: key), side: .host)
        try writer.writeClipboardCounter(ClipboardCounter(scope: scope, side: .host, sequence: 2, generation: 0, seenRemote: 0, key: key), side: .host)
        guard case .received(let latest)? = reader.readClipboardCounters(side: .host, after: 1).first else { return XCTFail("Immutable successor missing") }
        XCTAssertEqual(latest.sequence, 2)
        XCTAssertTrue(latest.valid(scope: scope, side: .host, key: key))
    }

    func testBoundedNamespaceSkipsMalformedLatestAndPreservesScope() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: root) }
        let bridge = try BridgeDirectory(url: root), scope = ClipboardScope(instance: UUID(), session: UUID(), nonce: UUID(), expiry: Date().addingTimeInterval(60))
        let key = SymmetricKey(size: .bits256)
        var diagnostics = ClipboardHeartbeatDiagnostics(), state = ClipboardHeartbeatState()
        try bridge.writeClipboardCounter(ClipboardCounter(scope: scope, side: .host, sequence: 1, generation: 0, seenRemote: 0, key: key), side: .host)
        try Data("{}".utf8).write(to: root.appendingPathComponent("host-counter-2.json"))
        try Data(repeating: 0, count: 4097).write(to: root.appendingPathComponent("host-counter-3.json"))
        try Data("extra".utf8).write(to: root.appendingPathComponent("host-counter-04.json"))
        try Data("extra".utf8).write(to: root.appendingPathComponent("host-counter-8193.json"))
        try FileManager.default.createSymbolicLink(at: root.appendingPathComponent("host-counter-4.json"), withDestinationURL: root.appendingPathComponent("host-counter-1.json"))
        try bridge.writeClipboardCounter(ClipboardCounter(scope: scope, side: .host, sequence: 5, generation: 0, seenRemote: 0, key: SymmetricKey(size: .bits256)), side: .host)
        let unrelated = root.appendingPathComponent("unrelated")
        try Data("non-counter synthetic".utf8).write(to: unrelated)
        try FileManager.default.linkItem(at: unrelated, to: root.appendingPathComponent("host-counter-6.json"))
        try bridge.writeClipboardCounter(ClipboardCounter(scope: scope, side: .host, sequence: 50, generation: 0, seenRemote: 0, key: key), side: .host)
        let outcomes = bridge.readClipboardCounters(side: .host, after: 0)
        XCTAssertTrue(outcomes.contains { if case .invalid = $0 { return true }; return false })
        for item in outcomes {
            if diagnostics.observe(item, heartbeat: &state, scope: scope, side: .host, key: key, elapsed: .seconds(1)) != nil { break }
        }
        XCTAssertEqual(state.sequence, 1, "Invalid highest filenames must not starve the valid bounded witness")
        XCTAssertThrowsError(try ClipboardCounter(scope: scope, side: .host, sequence: 8193, generation: 0, seenRemote: 0, key: key))
        XCTAssertThrowsError(try ClipboardCounter(scope: scope, side: .host, sequence: 1, generation: 0, seenRemote: 0, transferSequence: 2, key: key))
        bridge.removeClipboardSlots(side: .host)
        XCTAssertTrue(FileManager.default.fileExists(atPath: root.appendingPathComponent("host-counter-04.json").path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: root.appendingPathComponent("host-counter-8193.json").path))
        XCTAssertEqual(try Data(contentsOf: unrelated), Data("non-counter synthetic".utf8))
        for index in 0...ClipboardSlot.directoryLimit { try Data().write(to: root.appendingPathComponent("extra-\(index)")) }
        guard case .invalid? = bridge.readClipboardCounters(side: .host, after: 1).first else { return XCTFail("Oversized dedicated directory must fail closed") }
    }

    func testCiphertextSlotBindingAndCounterPointerTampering() throws {
        let scope = ClipboardScope(instance: UUID(), session: UUID(), nonce: UUID(), expiry: Date().addingTimeInterval(60))
        let key = SymmetricKey(size: .bits256)
        let marker = ClipboardTransfer(scope: scope, sourceGeneration: 8, destinationGeneration: 4, text: "SYNTHETIC_CLIPBOARD_MARKER")
        let encrypted = try ClipboardCiphertext(transfer: marker, side: .guest, sequence: 2, key: key)
        var payload = try XCTUnwrap(JSONSerialization.jsonObject(with: JSONEncoder().encode(encrypted)) as? [String: Any])
        payload["sequence"] = 3
        let relocated = try JSONDecoder().decode(ClipboardCiphertext.self, from: JSONSerialization.data(withJSONObject: payload))
        XCTAssertThrowsError(try relocated.open(key: key))
        let counter = try ClipboardCounter(scope: scope, side: .guest, sequence: 3, generation: 8, seenRemote: 0, transferSequence: 2, key: key)
        var fields = try XCTUnwrap(JSONSerialization.jsonObject(with: JSONEncoder().encode(counter)) as? [String: Any])
        fields["transferSequence"] = 3
        let changed = try JSONDecoder().decode(ClipboardCounter.self, from: JSONSerialization.data(withJSONObject: fields))
        XCTAssertFalse(changed.valid(scope: scope, side: .guest, key: key))
    }
}


extension ClipboardSharingTests {
    func testImmutableEncryptedRoundTripAndExactOwnedAcknowledgement() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: root) }
        let host = try BridgeDirectory(url: root), guest = try BridgeDirectory(url: root)
        let scope = ClipboardScope(instance: UUID(), session: UUID(), nonce: UUID(), expiry: Date().addingTimeInterval(60))
        let key = SymmetricKey(size: .bits256)
        let first = ClipboardTransfer(scope: scope, sourceGeneration: 3, destinationGeneration: 4, text: "SYNTHETIC_HOST")
        let second = ClipboardTransfer(scope: scope, sourceGeneration: 5, destinationGeneration: 3, text: "SYNTHETIC_GUEST")
        try host.writeClipboardCiphertext(ClipboardCiphertext(transfer: first, side: .host, sequence: 2, key: key), side: .host, sequence: 2)
        try host.writeClipboardCounter(ClipboardCounter(scope: scope, side: .host, sequence: 2, generation: 3, seenRemote: 0, transferSequence: 2, key: key), side: .host)
        guard case .received(let hc)? = guest.readClipboardCounters(side: .host, after: 0).first else { return XCTFail("Missing host counter") }
        XCTAssertTrue(hc.valid(scope: scope, side: .host, key: key)); XCTAssertEqual(try guest.readClipboardCiphertext(side: .host, sequence: hc.transferSequence).open(key: key), first)
        try guest.writeClipboardCiphertext(ClipboardCiphertext(transfer: second, side: .guest, sequence: 3, key: key), side: .guest, sequence: 3)
        try guest.writeClipboardCounter(ClipboardCounter(scope: scope, side: .guest, sequence: 3, generation: 5, seenRemote: 3, transferSequence: 3, key: key), side: .guest)
        guard case .received(let gc)? = host.readClipboardCounters(side: .guest, after: 0).first else { return XCTFail("Missing guest counter") }
        XCTAssertTrue(gc.valid(scope: scope, side: .guest, key: key)); XCTAssertEqual(try host.readClipboardCiphertext(side: .guest, sequence: gc.transferSequence).open(key: key), second)
        XCTAssertEqual(gc.seenRemote, first.sourceGeneration)
        host.removeClipboardSlot(side: .host, kind: .encrypted, sequence: hc.transferSequence)
        XCTAssertThrowsError(try guest.readClipboardCiphertext(side: .host, sequence: hc.transferSequence))
        XCTAssertEqual(try host.readClipboardCiphertext(side: .guest, sequence: gc.transferSequence).open(key: key), second)
        try host.writeClipboardCounter(ClipboardCounter(scope: scope, side: .host, sequence: 3, generation: 3, seenRemote: 5, key: key), side: .host)
        guest.removeClipboardSlot(side: .guest, kind: .encrypted, sequence: gc.transferSequence)
        XCTAssertThrowsError(try host.readClipboardCiphertext(side: .guest, sequence: gc.transferSequence))
    }
}
