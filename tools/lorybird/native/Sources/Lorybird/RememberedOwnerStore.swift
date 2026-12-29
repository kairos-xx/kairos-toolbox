import Darwin
import Foundation
import LocalAuthentication
import Security
import LorybirdProtocol

/// Local OS Keychain holds only a non-secret, exact-code-identity-bound owner preference.
enum RememberedOwnerStore {
    static var identity: String? {
        var selfCode: SecCode?
        guard SecCodeCopySelf(SecCSFlags(), &selfCode) == errSecSuccess, let selfCode else { return nil }
        var staticCode: SecStaticCode?
        guard SecCodeCopyStaticCode(selfCode, SecCSFlags(), &staticCode) == errSecSuccess, let staticCode else { return nil }
        var info: CFDictionary?
        guard SecCodeCopySigningInformation(staticCode, SecCSFlags(rawValue: kSecCSSigningInformation), &info) == errSecSuccess,
              let values = info as? [String: Any], let identifier = values[kSecCodeInfoIdentifier as String] as? String,
              identifier == Bundle.main.bundleIdentifier, let digest = values[kSecCodeInfoUnique as String] as? Data else { return nil }
        return identifier + ":" + digest.map { String(format: "%02x", $0) }.joined()
    }
    private static var query: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "com.kairos.lorybird.owner-controls.v1", kSecAttrAccount as String: String(geteuid())]
    }
    private static func noninteractiveContext() -> LAContext { let context = LAContext(); context.interactionNotAllowed = true; return context }
    static func load() -> RememberedOwnerPolicy? {
        guard let identity else { return nil }
        var lookup = query; lookup[kSecReturnData as String] = true; lookup[kSecMatchLimit as String] = kSecMatchLimitOne; lookup[kSecUseAuthenticationContext as String] = noninteractiveContext()
        var result: CFTypeRef?
        guard SecItemCopyMatching(lookup as CFDictionary, &result) == errSecSuccess, let data = result as? Data, data.count <= 16_384,
              let policy = try? JSONDecoder().decode(RememberedOwnerPolicy.self, from: data), policy.valid(uid: geteuid(), appIdentity: identity) else { return nil }
        return policy
    }
    static func save(_ policy: RememberedOwnerPolicy) throws {
        guard let identity, policy.valid(uid: geteuid(), appIdentity: identity) else { throw WireError.invalid }
        let data = try JSONEncoder().encode(policy)
        // Explicit owner action only. No bearer token, credential or guest data is stored.
        var query = query; query[kSecUseAuthenticationContext as String] = noninteractiveContext()
        let status = SecItemUpdate(query as CFDictionary, [kSecValueData as String: data] as CFDictionary)
        if status == errSecItemNotFound {
            var item = Self.query; item[kSecValueData as String] = data; item[kSecUseAuthenticationContext as String] = noninteractiveContext()
            guard SecItemAdd(item as CFDictionary, nil) == errSecSuccess else { throw WireError.io }
        } else if status != errSecSuccess { throw WireError.io }
        guard load() == policy else { throw WireError.io }
    }
    static func forget() throws {
        var query = query; query[kSecUseAuthenticationContext as String] = noninteractiveContext()
        let status = SecItemDelete(query as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else { throw WireError.io }
    }
}
