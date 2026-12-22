import SwiftUI
import AppKit
import AVControlCore

@main
@MainActor
struct AVControlApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    @StateObject private var model = AppModel.shared

    init() {
        UserDefaults.standard.register(defaults: [SettingsKey.autoStartServer: true, SettingsKey.keepAwake: true])
    }

    var body: some Scene {
        MenuBarExtra {
            MenuContentView()
                .environmentObject(model)
        } label: {
            Image(systemName: model.menuBarSymbol)
        }
        .menuBarExtraStyle(.window)

        Window("Control Server Logs", id: "logs") {
            LogsView(store: model.logStore)
        }
        .defaultSize(width: 820, height: 480)

        Window("Control Server Configuration", id: "configuration") {
            ConfigurationView()
                .environmentObject(model)
        }
        .windowResizability(.contentSize)
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    private var signalSources: [DispatchSourceSignal] = []

    func applicationDidFinishLaunching(_ notification: Notification) {
        // The Mac is a server: no App Nap, and no idle sleep unless that is turned off in the menu.
        KeepAwake.apply(UserDefaults.standard.bool(forKey: SettingsKey.keepAwake))

        // `kill <pid>` / Ctrl-C should stop the server too, not leave it behind.
        for sig in [SIGTERM, SIGINT, SIGHUP] {
            signal(sig, SIG_IGN)
            let source = DispatchSource.makeSignalSource(signal: sig, queue: .main)
            source.setEventHandler { NSApplication.shared.terminate(nil) }
            source.resume()
            signalSources.append(source)
        }

        AppModel.shared.programFeed.start()
        AppModel.shared.advertiser.start()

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
