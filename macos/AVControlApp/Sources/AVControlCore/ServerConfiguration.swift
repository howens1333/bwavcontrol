import Foundation

public struct ServerRuntime {
    public let python: URL
    public let serverScript: URL
}

public struct ServerLaunchConfiguration {
    public let runtime: ServerRuntime
    public let dataDirectory: URL
    public let port: Int
    public let environment: [String: String]
    /// Values that must be scrubbed from anything we log.
    public let secrets: [String]
}

/// Finds the bundled Python and server inside AVControl.app.
public enum ServerLocator {
    public static func locate() throws -> ServerRuntime {
        let env = ProcessInfo.processInfo.environment
        let fm = FileManager.default
        let python: URL
        let serverDirectory: URL

        // Developer override for running from `swift run` without a bundle.
        if let p = env["AVCONTROL_PYTHON"], let d = env["AVCONTROL_SERVER_DIR"] {
            python = URL(fileURLWithPath: p)
            serverDirectory = URL(fileURLWithPath: d, isDirectory: true)
        } else if let resources = Bundle.main.resourceURL {
            python = resources.appendingPathComponent("python/bin/python3")
            serverDirectory = resources.appendingPathComponent("server", isDirectory: true)
        } else {
            throw ServerError.runtimeMissing("Control Server is missing its Resources folder. Reinstall the app.")
        }

        let script = serverDirectory.appendingPathComponent("server.py")
        guard fm.isExecutableFile(atPath: python.path) else {
            throw ServerError.runtimeMissing("The bundled Python runtime is missing (\(python.path)). Reinstall Control Server.")
        }
        guard fm.fileExists(atPath: script.path) else {
            throw ServerError.runtimeMissing("The server files are missing (\(script.path)). Reinstall Control Server.")
        }
        return ServerRuntime(python: python, serverScript: script)
    }
}

public enum ServerConfigurationBuilder {
    /// Builds the launch configuration from the bundle, credentials file and settings.
    /// The child gets a minimal, explicit environment: nothing is inherited
    /// from whatever launched the app.
    public static func build(defaults: UserDefaults = .standard) throws -> ServerLaunchConfiguration {
        let runtime = try ServerLocator.locate()

        let room = Room.current(defaults)
        // The Kids Room doesn't use Planning Center.
        let clientID = room == .kids ? "" : CredentialStore.read(.clientID) ?? ""
        let token = room == .kids ? "" : CredentialStore.read(.personalAccessToken) ?? ""
        guard room == .kids || (!clientID.isEmpty && !token.isEmpty) else {
            throw ServerError.missingCredentials
        }

        let dataDirectory = AppPaths.applicationSupport
        var env: [String: String] = [
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "HOME": NSHomeDirectory(),
            "TMPDIR": NSTemporaryDirectory(),
            "LANG": "en_US.UTF-8",
            "PYTHONUNBUFFERED": "1",        // log lines appear immediately
            "PYTHONDONTWRITEBYTECODE": "1", // never write into the signed bundle
            "PYTHONNOUSERSITE": "1",        // ignore the user's own Python packages
            "PYTHONIOENCODING": "utf-8",
            "AVCONTROL_DATA_DIR": dataDirectory.path,
            "AVCONTROL_VERSION": AppInfo.version,
            "AVCONTROL_ROOM": room.rawValue,
            "PCO_CLIENT_ID": clientID,
            "PCO_PAT": token,
            "AVCONTROL_LIVE_TOKEN": LiveFeed.token,
        ]
        if FileManager.default.fileExists(atPath: "/etc/ssl/cert.pem") {
            env["SSL_CERT_FILE"] = "/etc/ssl/cert.pem"
        }

        // Optional PIN for controls. No PIN = nothing is locked.
        if let pin = CredentialStore.read(.controlPIN) { env["AVCONTROL_PIN"] = pin }

        // Welcome screen on the touchscreens. 0 minutes = only when the logo is tapped.
        env["AVCONTROL_WELCOME_MINUTES"] = String(defaults.integer(forKey: SettingsKey.welcomeMinutes))
        env["AVCONTROL_WELCOME_TITLE"] = defaults.string(forKey: SettingsKey.welcomeTitle) ?? ""

        // The mic buttons on Today's Plan. Unset = the server's own list.
        let mics = defaults.string(forKey: SettingsKey.mics) ?? ""
        if !mics.isEmpty { env["AVCONTROL_MICS"] = mics }

        // Optional Companion overrides. Blank = keep server.py's own default.
        if room == .kids { env["COMPANION_HOST"] = room.companionHost }
        if let host = try address(SettingsKey.companionHost, name: "Companion", defaults) { env["COMPANION_HOST"] = host }
        // Set only when REAPER is on another Mac that also runs AVControl.
        if let host = try address(SettingsKey.reaperHost, name: "Reaper Mac", defaults) { env["REAPER_HOST"] = host }
        // A folder of PDFs for the Guides page, such as one OneDrive syncs.
        let guides = defaults.string(forKey: SettingsKey.guidesFolder) ?? ""
        if !guides.isEmpty { env["AVCONTROL_GUIDES_DIR"] = guides }
        // More folders, each its own tab there.
        let more = defaults.string(forKey: SettingsKey.guidesMoreFolders) ?? ""
        if !more.isEmpty { env["AVCONTROL_GUIDES_MORE"] = more }
        let portText = (defaults.string(forKey: SettingsKey.companionPort) ?? "").trimmingCharacters(in: .whitespaces)
        if !portText.isEmpty {
            guard let port = Int(portText), (1...65535).contains(port) else {
                throw ServerError.invalidConfiguration("The Companion port “\(portText)” is not valid. Fix it in Configuration….")
            }
            env["COMPANION_PORT"] = String(port)
        }

        return ServerLaunchConfiguration(runtime: runtime,
                                         dataDirectory: dataDirectory,
                                         port: AppPaths.serverPort,
                                         environment: env,
                                         secrets: [clientID, token, LiveFeed.token].filter { !$0.isEmpty })
    }

    /// A host name or IP address from settings; nil when left blank.
    private static func address(_ key: String, name: String, _ defaults: UserDefaults) throws -> String? {
        let host = (defaults.string(forKey: key) ?? "").trimmingCharacters(in: .whitespaces)
        if host.isEmpty { return nil }
        let allowed = CharacterSet(charactersIn: "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-")
        guard host.unicodeScalars.allSatisfy(allowed.contains) else {
            throw ServerError.invalidConfiguration("The \(name) address “\(host)” is not valid. Fix it in Configuration….")
        }
        return host
    }
}
