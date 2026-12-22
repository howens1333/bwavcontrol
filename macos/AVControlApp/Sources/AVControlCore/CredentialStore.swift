import Foundation

public enum CredentialAccount: String {
    case clientID = "PCO_CLIENT_ID"
    case personalAccessToken = "PCO_PAT"
    /// Optional. Asked for before a touchscreen can control equipment.
    case controlPIN = "AVCONTROL_PIN"
}

/// Planning Center credentials live in a private file in Application Support:
///
///     ~/Library/Application Support/AVControl/credentials.json   (mode 0600, folder 0700)
///
/// Only your macOS user account can read it, it is excluded from backups, and
/// it is never in the repository, the app bundle, the UI, or the logs.
///
/// Why not the Keychain? An ad-hoc-signed app gets a new code identity on every
/// update, so macOS would ask "allow AVControl to use your confidential
/// information?" after each update, and the server cannot start until someone
/// clicks Allow on that Mac. A file has no such prompt, so unattended updates
/// (Sparkle) keep working.
public enum CredentialStore {
    /// Overridable for tests.
    public static var fileURL: URL = AppPaths.applicationSupport.appendingPathComponent("credentials.json")
    private static let lock = NSLock()

    private static func load() -> [String: String] {
        guard let data = try? Data(contentsOf: fileURL),
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: String] else { return [:] }
        return object
    }

    /// Reads the secret itself. Only the server launcher calls this.
    public static func read(_ account: CredentialAccount) -> String? {
        lock.lock(); defer { lock.unlock() }
        guard let value = load()[account.rawValue], !value.isEmpty else { return nil }
        return value
    }

    /// Checks existence (the UI never needs the secret itself).
    public static func hasValue(_ account: CredentialAccount) -> Bool {
        read(account) != nil
    }

    public static func save(_ value: String, for account: CredentialAccount) throws {
        lock.lock(); defer { lock.unlock() }
        var all = load()
        all[account.rawValue] = value
        try write(all)
    }

    public static func delete(_ account: CredentialAccount) {
        lock.lock(); defer { lock.unlock() }
        var all = load()
        all.removeValue(forKey: account.rawValue)
        try? write(all)
    }

    private static func write(_ values: [String: String]) throws {
        let fm = FileManager.default
        let directory = fileURL.deletingLastPathComponent()
        do {
            try fm.createDirectory(at: directory, withIntermediateDirectories: true,
                                   attributes: [.posixPermissions: 0o700])
            try fm.setAttributes([.posixPermissions: 0o700], ofItemAtPath: directory.path)

            let data = try JSONSerialization.data(withJSONObject: values, options: [.sortedKeys])
            // Create with 0600 from the start (never briefly world-readable), then swap in atomically.
            let temporary = directory.appendingPathComponent(".credentials-\(UUID().uuidString).tmp")
            guard fm.createFile(atPath: temporary.path, contents: data, attributes: [.posixPermissions: 0o600]) else {
                throw ServerError.credentialFile("could not create \(temporary.lastPathComponent)")
            }
            if fm.fileExists(atPath: fileURL.path) {
                _ = try fm.replaceItemAt(fileURL, withItemAt: temporary)
            } else {
                try fm.moveItem(at: temporary, to: fileURL)
            }
            try fm.setAttributes([.posixPermissions: 0o600], ofItemAtPath: fileURL.path)

            var target = fileURL
            var flags = URLResourceValues()
            flags.isExcludedFromBackup = true
            try? target.setResourceValues(flags)
        } catch let error as ServerError {
            throw error
        } catch {
            throw ServerError.credentialFile(error.localizedDescription)
        }
    }
}
