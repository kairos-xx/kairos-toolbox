import CryptoKit
import Darwin
import Foundation
import LorybirdProtocol

/// Native owner-approved, per-instance, clipboard-only session. No ordinary command lease or socket is created.
@MainActor final class ClipboardSession {
    let scope: ClipboardScope
    let directory: URL
    private let bridge: BridgeDirectory
    private let privateKey = Curve25519.KeyAgreement.PrivateKey()
    private let offerDeadline = Date().addingTimeInterval(5 * 60)
    private var peer: ClipboardPeer?
    var active: Bool { peer?.ready == true }
    init(root: URL, instance: UUID) throws {
        scope = ClipboardScope(instance: instance, session: UUID(), nonce: UUID(), expiry: Date().addingTimeInterval(30 * 60))
        directory = root.appendingPathComponent("clipboard-\(scope.session.uuidString)", isDirectory: true)
        guard mkdir(directory.path, 0o700) == 0 else { throw WireError.io }
        do {
            bridge = try BridgeDirectory(url: directory)
            try bridge.write(ClipboardOffer(scope: scope, publicKey: privateKey.publicKey.rawRepresentation), name: "clipboard-offer.json", max: 4096)
        } catch { _ = rmdir(directory.path); throw error }
    }
    func tick() throws {
        guard scope.valid(at: Date()) else { throw WireError.revoked }
        if let peer { try peer.tick(); return }
        guard offerDeadline > Date() else { throw WireError.timeout }
        guard let receipt = try? bridge.read(ClipboardAcceptance.self, name: "clipboard-accepted.json", max: 4096) else { return }
        guard receipt.scope == scope else { throw WireError.invalid }
        let key = try ClipboardKeyAgreement.key(privateKey: privateKey, peer: receipt.publicKey, scope: scope)
        try bridge.write(scope, name: "clipboard-active.json", max: 4096)
        peer = try ClipboardPeer(bridge: bridge, scope: scope, side: .host, key: key)
    }
    func revoke() {
        bridge.remove("clipboard-active.json"); peer?.stop(); peer = nil
        for name in ["clipboard-offer.json", "clipboard-accepted.json"] { bridge.remove(name) }
        bridge.removeClipboardSlots(side: .host); bridge.removeClipboardSlots(side: .guest)
        // Never recursively delete guest-controlled files. Any stranded encrypted payload has no persisted private key.
        _ = rmdir(directory.path)
    }
}
