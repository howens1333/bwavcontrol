import AVControlCore
import SwiftUI

/// What this Mac shares with Control Server, and how each device is doing.
@MainActor
struct DevicesView: View {
    @EnvironmentObject private var model: ClientModel
    @ObservedObject var sharing: DeviceSharing
    @ObservedObject var calls: KidsCalls
    @State private var pin = ""
    @State private var atLogin = false        // read when the window opens: asking macOS is slow, and this runs on every reading
    @State private var loginProblem: String?

    var body: some View {
        Form {
            Section {
                Toggle("Share devices plugged into this Mac", isOn: Binding(get: { sharing.isOn }, set: { sharing.turn(on: $0) }))
                    .disabled(model.server == nil)
                Text(model.server == nil ? "Choose a Control Server first."
                     : "Control Server uses them as if they were plugged into it. Keep Control open; closing its window is fine.")
                    .font(.caption).foregroundStyle(.secondary)
                if sharing.isOn { access }
            }
            if sharing.isOn, sharing.host.link == .connected {
                Section("On this Mac") {
                    LabeledContent("Sound meter", value: sharing.host.level ?? sharing.host.meter.title).monospacedDigit()
                    if sharing.host.meter == .notResponding {
                        Text("Switch the meter off, take its batteries out for 30 seconds, then plug it straight into this Mac. On a hub or KVM, a stuck meter can stop the keyboard and mouse too.")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    if sharing.host.meter == .accessDenied {
                        Text("Allow Control in System Settings › Privacy & Security › Input Monitoring, then plug the meter in again.")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    LabeledContent("ATEM video", value: sharing.host.program.title)
                    if sharing.host.program == .noPermission {
                        Text("Allow Control in System Settings › Privacy & Security › Camera.").font(.caption).foregroundStyle(.secondary)
                    }
                    LabeledContent("REAPER", value: sharing.host.reaper == .open ? "Open" : sharing.host.reaper == .closed ? "Installed, not open" : "Not installed")
                }
            }
            Section("Alerts") {
                LabeledContent("Kids Room calls for help", value: !calls.isOn ? "Off" : calls.permission == .blocked ? "Notifications are blocked" : "On")
                if !calls.isOn {
                    Text("Turn on Notifications for this Mac in Control, on the Devices page.").font(.caption).foregroundStyle(.secondary)
                }
                if calls.permission == .blocked {
                    Text("Allow Control in System Settings › Notifications.").font(.caption).foregroundStyle(.orange)
                }
                Button("Try a Notification") { Task { await calls.tryNotification() } }
            }
            Section {
                Toggle("Open Control at login", isOn: Binding(get: { atLogin }, set: setLogin))
                if let loginProblem { Text(loginProblem).font(.caption).foregroundStyle(.orange) }
            }
        }
        .formStyle(.grouped)
        .frame(width: 460)
        .onAppear {
            sharing.seen()
            atLogin = LaunchAtLogin.isEnabled
            Task { await calls.checkPermission() }
        }
    }

    @ViewBuilder private var access: some View {
        switch sharing.step {
        case .asking:
            LabeledContent("Server", value: "Connecting…")
        case .needsPIN:
            pinField(nil)
        case .failed(let message):
            pinField(message)
        case .idle:
            LabeledContent("Server", value: sharing.host.link == .connected ? "Connected" : "Connecting…")
        }
    }

    private func pinField(_ problem: String?) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text("PIN")
                // Forms draw fields without an outline, which hides an empty one.
                SecureField("PIN", text: $pin, prompt: Text("Type it here"))
                    .labelsHidden()
                    .textFieldStyle(.roundedBorder)
                    .onSubmit(enter)
                Button("Continue", action: enter)
            }
            Text(problem ?? "Type the PIN the touchscreens ask for. It’s only needed once on this Mac.").font(.caption).foregroundStyle(problem == nil ? Color.secondary : Color.orange)
        }
    }

    private func enter() {
        sharing.letIn(pin: pin.isEmpty ? nil : pin, pressed: true)
        pin = ""
    }

    private func setLogin(_ on: Bool) {
        do { try LaunchAtLogin.set(on); loginProblem = nil }
        catch { loginProblem = "Couldn’t change that: \(error.localizedDescription)" }
        atLogin = LaunchAtLogin.isEnabled
        if on && LaunchAtLogin.needsApproval {
            loginProblem = "Approve Control in System Settings › General › Login Items."
            LaunchAtLogin.openSystemSettings()
        }
    }
}
