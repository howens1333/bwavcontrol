import SwiftUI
import AppKit
import AVControlCore

@main
@MainActor
struct AVControlApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    @StateObject private var model = AppModel.shared

    init() {
        UserDefaults.standard.register(defaults: [SettingsKey.autoStartServer: true])
    }

    var body: some Scene {
        MenuBarExtra {
            MenuContentView()
                .environmentObject(model)
        } label: {
            Image(systemName: model.menuBarSymbol)
        }
        .menuBarExtraStyle(.window)

        Window("AVControl Logs", id: "logs") {
            LogsView(store: model.logStore)
        }
        .defaultSize(width: 820, height: 480)

        Window("AVControl Configuration", id: "configuration") {
            ConfigurationView()
                .environmentObject(model)
        }
        .windowResizability(.contentSize)
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    private var activity: NSObjectProtocol?
    private var signalSources: [DispatchSourceSignal] = []

    func applicationDidFinishLaunching(_ notification: Notification) {
        // The Mac is a server: don't let App Nap throttle it. (System sleep is still allowed.)
        activity = ProcessInfo.processInfo.beginActivity(
            options: [.userInitiatedAllowingIdleSystemSleep],
            reason: "AVControl is serving the AV control web app")

        // `kill <pid>` / Ctrl-C should stop the server too, not leave it behind.
        for sig in [SIGTERM, SIGINT, SIGHUP] {
            signal(sig, SIG_IGN)
            let source = DispatchSource.makeSignalSource(signal: sig, queue: .main)
            source.setEventHandler { NSApplication.shared.terminate(nil) }
            source.resume()
            signalSources.append(source)
        }

        AppModel.shared.programFeed.start()

        if UserDefaults.standard.bool(forKey: SettingsKey.autoStartServer) {
            Task { await AppModel.shared.server.start() }
        }
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        let server = AppModel.shared.server
        guard server.hasLiveProcess else { return .terminateNow }
        Task {
            await server.shutdown()
            NSApplication.shared.reply(toApplicationShouldTerminate: true)
        }
        return .terminateLater
    }

    func applicationWillTerminate(_ notification: Notification) {
        AppModel.shared.server.forceKillIfRunning()
    }
}
