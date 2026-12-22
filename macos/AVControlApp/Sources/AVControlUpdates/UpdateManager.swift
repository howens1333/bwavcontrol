import SwiftUI
import Combine
import AppKit
import Sparkle

/// Wraps Sparkle. Updates are *never* installed without a click: Sparkle
/// shows its standard "Install Update" window only when the user asks (menu
/// bar item) or clicks the orange "Update available" button. Scheduled
/// background checks just light up that button, so nothing pops up in the
/// middle of a service.
///
/// In Control Server, installing quits the app normally (which stops the server first), swaps
/// the app, and relaunches it; "Start server when Control Server opens" then
/// brings the server back.
@MainActor
public final class UpdateManager: NSObject, ObservableObject, SPUStandardUserDriverDelegate {
    @Published public private(set) var canCheck = false
    /// Set when a scheduled check found a newer version that we're holding back.
    @Published public private(set) var availableVersion: String?
    @Published public var automaticChecks: Bool {
        didSet { controller?.updater.automaticallyChecksForUpdates = automaticChecks }
    }

    private var controller: SPUStandardUpdaterController!

    public override init() {
        automaticChecks = true
        super.init()
        controller = SPUStandardUpdaterController(startingUpdater: true,
                                                  updaterDelegate: nil,
                                                  userDriverDelegate: self)
        automaticChecks = controller.updater.automaticallyChecksForUpdates
        controller.updater.publisher(for: \.canCheckForUpdates).assign(to: &$canCheck)
    }

    public func checkNow() {
        NSApplication.shared.activate(ignoringOtherApps: true)
        controller.checkForUpdates(nil)
    }

    // MARK: SPUStandardUserDriverDelegate (gentle reminders for menu bar apps)

    public var supportsGentleScheduledUpdateReminders: Bool { true }

    /// Don't let Sparkle open a window by itself on a scheduled check
    /// unless the user is already looking at the app.
    public func standardUserDriverShouldHandleShowingScheduledUpdate(_ update: SUAppcastItem,
                                                              andInImmediateFocus immediateFocus: Bool) -> Bool {
        immediateFocus
    }

    public func standardUserDriverWillHandleShowingUpdate(_ handleShowingUpdate: Bool,
                                                   forUpdate update: SUAppcastItem,
                                                   state: SPUUserUpdateState) {
        if !handleShowingUpdate { availableVersion = update.displayVersionString }
    }

    public func standardUserDriverDidReceiveUserAttention(forUpdate update: SUAppcastItem) {
        availableVersion = nil
    }

    public func standardUserDriverWillFinishUpdateSession() {
        availableVersion = nil
    }
}
