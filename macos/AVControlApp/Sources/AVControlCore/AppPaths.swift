import Foundation

/// Where AVControl keeps things on disk. Nothing here depends on the current
/// working directory or on where the .app was installed.
public enum AppPaths {
    public static let bundleIdentifier = "app.bwavcontrol.AVControl"

    /// server.py binds this port (PORT in server.py). Keep the two in sync.
    public static let serverPort = 8080

    /// ~/Library/Application Support/AVControl  (announcements.json, plan_annotations.json, server.pid)
    public static var applicationSupport: URL {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("AVControl", isDirectory: true)
    }

    /// ~/Library/Logs/AVControl
    public static var logsDirectory: URL {
        FileManager.default.urls(for: .libraryDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Logs", isDirectory: true)
            .appendingPathComponent("AVControl", isDirectory: true)
    }

    public static var logFile: URL { logsDirectory.appendingPathComponent("server.log") }
    public static var pidFile: URL { applicationSupport.appendingPathComponent("server.pid") }

    public static func ensureDirectories() {
        for url in [applicationSupport, logsDirectory] {
            try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        }
    }
}

/// Version information stamped into Info.plist by macos/scripts/build_app.sh
/// from the repository's VERSION file.
public enum AppInfo {
    public static var version: String {
        Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "dev"
    }
    public static var name: String {
        Bundle.main.object(forInfoDictionaryKey: "CFBundleName") as? String ?? "Control"
    }
    public static var build: String {
        Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? ""
    }
    public static var displayVersion: String {
        (build.isEmpty || build == version) ? version : "\(version) (\(build))"
    }
}

/// Defaults that mirror server.py, used only to show hints in the UI.
public enum ServerDefaults {
    public static let companionHost = "192.168.0.100"
    public static let companionPort = 8000
}

public enum SettingsKey {
    public static let autoStartServer = "autoStartServer"
    public static let companionHost = "companionHost"
    public static let companionPort = "companionPort"
    public static let reaperHost = "reaperHost"
    public static let guidesFolder = "guidesFolder"
    public static let guidesMoreFolders = "guidesMoreFolders"
    public static let keepAwake = "keepAwake"
    public static let mics = "mics"
    public static let welcomeMinutes = "welcomeMinutes"
    public static let welcomeTitle = "welcomeTitle"
}
