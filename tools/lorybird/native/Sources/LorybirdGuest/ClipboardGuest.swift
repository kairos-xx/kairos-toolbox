import CryptoKit
import Foundation
import LorybirdProtocol

/// Guest's explicit clipboard-only mode does not request Accessibility, screen capture, shell or file permissions.
@MainActor enum ClipboardGuest {
    static func run(path: String) async {
        do {
            let root = URL(fileURLWithPath: path, isDirectory: true).standardizedFileURL
            guard root.path == root.resolvingSymlinksInPath().path, root.lastPathComponent.hasPrefix("ClipboardBridge-"),
                  let session = UUID(uuidString: String(root.lastPathComponent.dropFirst(16))) else { throw WireError.invalid }
            let bridge = try BridgeDirectory(url: root)
            let offer = try bridge.read(ClipboardOffer.self, name: "clipboard-offer.json", max: 4096)
            guard offer.scope.session == session, offer.scope.valid(at: Date()), (try? bridge.read(ClipboardScope.self, name: "clipboard-active.json", max: 4096)) == nil else { throw WireError.revoked }
            print("Clipboard Sharing for VM \(offer.scope.instance.uuidString.prefix(8)): bidirectional automatic plain-text synchronization, up to 4 KiB, until revoked or expired. Clipboard text may be sensitive. No shell, files, screen or keyboard access. Type ALLOW CLIPBOARD to enable or anything else to cancel.")
            guard readLine() == "ALLOW CLIPBOARD", offer.scope.valid(at: Date()), try bridge.read(ClipboardOffer.self, name: "clipboard-offer.json", max: 4096) == offer else { return }
            let privateKey = Curve25519.KeyAgreement.PrivateKey()
            let key = try ClipboardKeyAgreement.key(privateKey: privateKey, peer: offer.publicKey, scope: offer.scope)
            try bridge.write(ClipboardAcceptance(scope: offer.scope, publicKey: privateKey.publicKey.rawRepresentation), name: "clipboard-accepted.json", max: 4096)
            let until = Date().addingTimeInterval(15)
            while (try? bridge.read(ClipboardScope.self, name: "clipboard-active.json", max: 4096)) != offer.scope {
                guard Date() < until, try bridge.read(ClipboardOffer.self, name: "clipboard-offer.json", max: 4096) == offer else { throw WireError.revoked }
                try await Task.sleep(nanoseconds: 200_000_000)
            }
            let peer = try ClipboardPeer(bridge: bridge, scope: offer.scope, side: .guest, key: key)
            defer { peer.stop(); bridge.remove("clipboard-accepted.json") }
            print("Clipboard Sharing awaiting peer readiness. No clipboard content is read.")
            var announced = false
            while offer.scope.valid(at: Date()) {
                try peer.tick()
                if peer.ready && !announced {
                    announced = true
                    print("Clipboard Sharing on. No initial clipboard transferred. Control-C or the host toggle turns it off.")
                }
                try await Task.sleep(nanoseconds: 400_000_000)
            }
        } catch { print("Clipboard Sharing ended: \(ClipboardFailure.label(error)).") }
    }
}
