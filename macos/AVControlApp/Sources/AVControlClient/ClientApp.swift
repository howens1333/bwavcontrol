import SwiftUI
import AppKit
import AVControlCore

/// AV Control: a window onto AV Server for the other Macs in the booth. It
/// holds no settings of its own beyond which server to open.
@main
@MainActor
struct ClientApp: App {
    @NSApplicationDelegateAdaptor(ClientDelegate.self) private var delegate
    @StateObject private var model = ClientModel.shared

    var body: some Scene {
        Window("AV Control", id: "main") {
            ClientView()
                .environmentObject(model)
                // Below 1000 the pages switch to the touchscreen layout.
                .frame(minWidth: 1040, minHeight: 680)
        }
        .defaultSize(width: 1440, height: 900)
        .commands {
            CommandGroup(after: .appInfo) {
                Button("Check for Updates…") { model.updates.checkNow() }
                    .disabled(!model.updates.canCheck)
            }
            CommandGroup(replacing: .newItem) {
                Button("Change Server…") { model.changeServer() }
            }
            CommandGroup(before: .toolbar) {
                Button("Reload") { model.reload() }.keyboardShortcut("r")
                Button("Home") { model.goHome() }.keyboardShortcut("h", modifiers: [.command, .shift])
                Divider()
            }
        }
    }
}

@MainActor
final class ClientDelegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) { ClientModel.shared.start() }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}
