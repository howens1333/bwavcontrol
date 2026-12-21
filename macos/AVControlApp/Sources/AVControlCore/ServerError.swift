import Foundation
import Security

public enum ServerError: LocalizedError {
    case missingCredentials
    case runtimeMissing(String)
    case invalidConfiguration(String)
    case keychain(OSStatus)

    public var errorDescription: String? {
        switch self {
        case .missingCredentials:
            return "Planning Center credentials are not set. Open Configuration… and enter them."
        case .runtimeMissing(let detail):
            return detail
        case .invalidConfiguration(let detail):
            return detail
        case .keychain(let status):
            let text = SecCopyErrorMessageString(status, nil) as String? ?? "status \(status)"
            return "Keychain error: \(text)"
        }
    }

    /// True when the fix is to open the Configuration window.
    public var needsConfiguration: Bool {
        switch self {
        case .missingCredentials, .invalidConfiguration: return true
        default: return false
        }
    }
}
