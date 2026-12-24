import SwiftUI
import AppKit
import AVControlCore

@MainActor
struct MenuContentView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.openWindow) private var openWindow
    @AppStorage(SettingsKey.autoStartServer) private var autoStart = true
    @AppStorage(SettingsKey.room) private var room = Room.auditorium
    @AppStorage(SettingsKey.keepAwake) private var keepAwake = true
    @State private var launchAtLogin = LaunchAtLogin.isEnabled
    @State private var loginMessage: String?
    @State private var copied = false

    private var server: ServerProcessManager { model.server }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            header
            if let version = model.updates.availableVersion {
                Button { model.updates.checkNow() } label: {
                    Label("Update available: v\(version)…", systemImage: "arrow.down.circle.fill")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent)
                .tint(.orange)
            }
            statusBlock
            Divider()
            controls
            Button {
                if let url = URL(string: "http://localhost:\(AppPaths.serverPort)") { NSWorkspace.shared.open(url) }
            } label: {
                Label("Open Control", systemImage: "safari").frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent)
            .disabled(server.state != .running)
            Divider()
            Group {
                menuButton("View Logs…", "text.alignleft") { show("logs") }
                menuButton("Configuration…", "gearshape") { show("configuration") }
                if room == .kids {
                    menuButton("Room Settings…", "slider.horizontal.3") {
                        if let url = URL(string: "http://localhost:\(AppPaths.serverPort)/setup") { NSWorkspace.shared.open(url) }
                    }
                    .disabled(server.state != .running)
                }
                menuButton("Check for Updates…", "arrow.triangle.2.circlepath") { model.updates.checkNow() }
                    .disabled(!model.updates.canCheck)
            }
            Divider()
            Toggle("Launch at Login", isOn: launchBinding)
            if let loginMessage {
                Text(loginMessage).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            Toggle("Start server when Control Server opens", isOn: $autoStart)
            Toggle("Keep this Mac awake", isOn: Binding(
                get: { keepAwake },
                set: { keepAwake = $0; KeepAwake.apply($0) }))
                .help("The display can still turn off.")
            Toggle("Check for updates automatically", isOn: Binding(
                get: { model.updates.automaticChecks },
                set: { model.updates.automaticChecks = $0 }))
            Divider()
            Button("Quit Control Server") { NSApplication.shared.terminate(nil) }
                .keyboardShortcut("q")
                .buttonStyle(.borderless)
        }
        .toggleStyle(.checkbox)
        .padding(14)
        .frame(width: 300)
        .onAppear {
            launchAtLogin = LaunchAtLogin.isEnabled
            model.network.refresh()
        }
    }

    // MARK: Sections

    private var header: some View {
        HStack(alignment: .firstTextBaseline) {
            Text("Control Server").font(.headline)
            Spacer()
            Text("v\(AppInfo.displayVersion)").font(.caption).foregroundStyle(.secondary)
        }
    }

    private var statusBlock: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                Circle().fill(statusColor).frame(width: 9, height: 9)
                Text(server.state.title).fontWeight(.medium)
            }
            if case .failed(let message) = server.state {
                Text(message)
                    .font(.caption).foregroundStyle(.red)
                    .fixedSize(horizontal: false, vertical: true)
                if server.failureNeedsConfiguration {
                    Button("Open Configuration…") { show("configuration") }
                        .controlSize(.small)
                }
            }
            row("Uptime") {
                if let started = server.startedAt {
                    TimelineView(.periodic(from: .now, by: 1)) { context in
                        Text(UptimeFormatter.string(from: context.date.timeIntervalSince(started)))
                            .monospacedDigit()
                    }
                } else {
                    Text("—").foregroundStyle(.secondary)
                }
            }
            row("Room") { Text(room.title) }
            if room == .auditorium {
                row("Program") {
                    Text(model.devices.program.title)
                        .foregroundStyle(model.devices.program == .live ? .primary : .secondary)
                }
            }
            if room == .auditorium, model.devices.meter != .disconnected {
                row("Meter") {
                    Text(model.devices.level ?? model.devices.meter.title).monospacedDigit()
                        .foregroundStyle(model.devices.meter == .live ? .primary : .secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if model.devices.meter == .accessDenied {
                    Text("Allow Control Server in System Settings › Privacy & Security › Input Monitoring, then plug the meter in again.")
                        .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
            }
            row("Address") {
                if let url = model.serverURL {
                    HStack(spacing: 4) {
                        Text(url).textSelection(.enabled)
                        Button {
                            NSPasteboard.general.clearContents()
                            NSPasteboard.general.setString(url, forType: .string)
                            copied = true
                            DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { copied = false }
                        } label: {
                            Image(systemName: copied ? "checkmark" : "doc.on.doc")
                        }
                        .buttonStyle(.borderless)
                        .help("Copy address")
                    }
                } else {
                    Text("No network connection").foregroundStyle(.secondary)
                }
            }
        }
    }

    private var controls: some View {
        HStack(spacing: 8) {
            Button("Start") { Task { await server.start() } }
                .disabled(!canStart)
            Button("Stop") { Task { await server.stop() } }
                .disabled(!canStop)
            Button("Restart") { Task { await server.restart() } }
                .disabled(!canStop && !canStart)
        }
        .controlSize(.regular)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    // MARK: Helpers

    private var canStart: Bool {
        switch server.state {
        case .stopped, .failed: return true
        default: return false
        }
    }

    private var canStop: Bool { server.state == .running }

    private var statusColor: Color {
        switch server.state {
        case .running: return .green
        case .starting, .stopping: return .orange
        case .stopped: return .gray
        case .failed: return .red
        }
    }

    private var launchBinding: Binding<Bool> {
        Binding(
            get: { launchAtLogin },
            set: { newValue in
                do {
                    try LaunchAtLogin.set(newValue)
                    loginMessage = nil
                } catch {
                    loginMessage = "Couldn’t change login item: \(error.localizedDescription)"
                }
                launchAtLogin = LaunchAtLogin.isEnabled
                if newValue && LaunchAtLogin.needsApproval {
                    loginMessage = "Approve Control Server in System Settings › General › Login Items."
                    LaunchAtLogin.openSystemSettings()
                }
            })
    }

    private func row<Content: View>(_ title: String, @ViewBuilder content: () -> Content) -> some View {
        HStack(alignment: .firstTextBaseline) {
            Text(title).foregroundStyle(.secondary).frame(width: 60, alignment: .leading)
            content()
            Spacer(minLength: 0)
        }
        .font(.callout)
    }

    private func menuButton(_ title: String, _ symbol: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Label(title, systemImage: symbol).frame(maxWidth: .infinity, alignment: .leading)
        }
        .buttonStyle(.borderless)
    }

    private func show(_ id: String) {
        openWindow(id: id)
        NSApplication.shared.activate(ignoringOtherApps: true)
    }
}
