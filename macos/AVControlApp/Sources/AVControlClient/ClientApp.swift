import SwiftUI
import AppKit
import AVControlCore

/// Control: a window onto Control Server for the other Macs in the booth. It
/// can also share the devices plugged into its own Mac (DeviceSharing).
@main
@MainActor
struct ClientApp: App {
    @NSApplicationDelegateAdaptor(ClientDelegate.self) private var delegate
    @StateObject private var model = ClientModel.shared

    var body: some Scene {
        Window("Control", id: "main") {
            ClientView()
                .environmentObject(model)
                // Below 1000 the pages switch to the touchscreen layout.
                .frame(minWidth: 1040, minHeight: 680)
        }
        .defaultSize(width: 1440, height: 900)
        .commands {
            CommandGroup(after: .appInfo) {
                DevicesCommand()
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

        Window("Devices on This Mac", id: "devices") {
            DevicesView(sharing: model.sharing, calls: model.calls).environmentObject(model)
        }
        .windowResizability(.contentSize)
    }
}

private struct DevicesCommand: View {
    @Environment(\.openWindow) private var openWindow
    var body: some View { Button("Devices on This Mac…") { openWindow(id: "devices") } }
}

@MainActor
final class ClientDelegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) { ClientModel.shared.start() }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        // Still needed: the server uses this Mac's devices, or it gets calls from the Kids Room.
        !ClientModel.shared.sharing.isOn && !ClientModel.shared.calls.isOn
    }

    /// Clicking the Dock icon brings the closed window back.
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows: Bool) -> Bool {
        if !hasVisibleWindows, let window = sender.windows.first(where: { $0.identifier?.rawValue.hasPrefix("main") == true }) {
            window.makeKeyAndOrderFront(nil)
            return false
        }
        return true
    }
}
