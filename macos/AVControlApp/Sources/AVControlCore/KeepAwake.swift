import Foundation

/// Stops the Mac from going to sleep by itself while AVControl is open, so the
/// touchscreens always get an answer. The display can still turn off, and
/// choosing Sleep from the Apple menu still works.
@MainActor
public enum KeepAwake {
    private static var activity: NSObjectProtocol?

    public static func apply(_ enabled: Bool) {
        let old = activity
        activity = ProcessInfo.processInfo.beginActivity(
            options: enabled ? .userInitiated : .userInitiatedAllowingIdleSystemSleep,
            reason: "Control Server is serving the AV control web app")
        if let old = old { ProcessInfo.processInfo.endActivity(old) }
    }
}
