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
/// Installing quits AVControl normally (which stops the server first), swaps
/// the app, and relaunches it; "Start server when AVControl opens" then
/// brings the server back.
@MainActor
final class UpdateManager: NSObject, ObservableObject, SPUStandardUserDriverDelegate {
    @Published private(set) var canCheck = false
    /// Set when a scheduled check found a newer version that we're holding back.
    @Published private(set) var availableVersion: String?
    @Published var automaticChecks: Bool {
        didSet { controller?.updater.automaticallyChecksForUpdates = automaticChecks }
    }

    private var controller: SPUStandardUpdaterController!

    override init() {
        automaticChecks = true
        super.init()
        controller = SPUStandardUpdaterController(startingUpdater: true,
                                                  updaterDelegate: nil,
                                                  userDriverDelegate: self)
        automaticChecks = controller.updater.automaticallyChecksForUpdates
        controller.updater.publisher(for: \.canCheckForUpdates).assign(to: &$canCheck)
    }

    func checkNow() {
        NSApplication.shared.activate(ignoringOtherApps: true)
        controller.checkForUpdates(nil)
    }

    // MARK: SPUStandardUserDriverDelegate (gentle reminders for menu bar apps)

    var supportsGentleScheduledUpdateReminders: Bool { true }

    /// Don't let Sparkle open a window by itself on a scheduled check
    /// unless the user is already looking at the app.
    func standardUserDriverShouldHandleShowingScheduledUpdate(_ update: SUAppcastItem,
                                                              andInImmediateFocus immediateFocus: Bool) -> Bool {
        immediateFocus
    }

    func standardUserDriverWillHandleShowingUpdate(_ handleShowingUpdate: Bool,
                                                   forUpdate update: SUAppcastItem,
                                                   state: SPUUserUpdateState) {
        if !handleShowingUpdate { availableVersion = update.displayVersionString }
    }

    func standardUserDriverDidReceiveUserAttention(forUpdate update: SUAppcastItem) {
        availableVersion = nil
    }

    func standardUserDriverWillFinishUpdateSession() {
        availableVersion = nil
    }
}
