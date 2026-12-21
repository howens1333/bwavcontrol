import Foundation
import Security

public enum CredentialAccount: String {
    case clientID = "PCO_CLIENT_ID"
    case personalAccessToken = "PCO_PAT"
}

/// Planning Center credentials live in the macOS Keychain, never in a file,
/// in the repository, in the app bundle, or in the logs.
public enum CredentialStore {
    private static let service = "app.bwavcontrol.AVControl.planning-center"

    private static func baseQuery(_ account: CredentialAccount) -> [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account.rawValue,
        ]
    }

    /// Reads the secret itself. Only the server launcher calls this.
    public static func read(_ account: CredentialAccount) -> String? {
        var query = baseQuery(account)
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var item: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess,
              let data = item as? Data,
              let value = String(data: data, encoding: .utf8) else { return nil }
        return value
    }

    /// Checks existence without reading the secret (so the UI never touches it).
    public static func hasValue(_ account: CredentialAccount) -> Bool {
        var query = baseQuery(account)
        query[kSecReturnAttributes as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var item: CFTypeRef?
        return SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess
    }

    public static func save(_ value: String, for account: CredentialAccount) throws {
        let data = Data(value.utf8)
        let status = SecItemUpdate(baseQuery(account) as CFDictionary,
                                   [kSecValueData as String: data] as CFDictionary)
        if status == errSecItemNotFound {
            var add = baseQuery(account)
            add[kSecValueData as String] = data
            let addStatus = SecItemAdd(add as CFDictionary, nil)
            guard addStatus == errSecSuccess else { throw ServerError.keychain(addStatus) }
        } else if status != errSecSuccess {
            throw ServerError.keychain(status)
        }
    }

    public static func delete(_ account: CredentialAccount) {
        SecItemDelete(baseQuery(account) as CFDictionary)
    }
}
