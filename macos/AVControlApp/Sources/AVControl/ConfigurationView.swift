import SwiftUI
import AppKit
import AVControlCore

/// Planning Center credentials (stored in a private file; never displayed) and
/// optional Companion address overrides.
@MainActor
struct ConfigurationView: View {
    @EnvironmentObject private var model: AppModel
    @AppStorage(SettingsKey.companionHost) private var companionHost = ""
    @AppStorage(SettingsKey.companionPort) private var companionPort = ""

    @State private var clientID = ""
    @State private var token = ""
    @State private var hasClientID = CredentialStore.hasValue(.clientID)
    @State private var hasToken = CredentialStore.hasValue(.personalAccessToken)
    @State private var message: String?
    @State private var messageIsError = false

    var body: some View {
        Form {
            Section("Planning Center") {
                TextField("Client ID (Application ID)", text: $clientID,
                          prompt: Text(hasClientID ? "Saved — leave blank to keep" : "Required"))
                SecureField("Personal Access Token (Secret)", text: $token,
                            prompt: Text(hasToken ? "Saved — leave blank to keep" : "Required"))
                Text("Saved in a private file only your Mac user account can read (not in the app or the repository). Never shown here or logged.")
                    .font(.caption).foregroundStyle(.secondary)
            }

            Section("Companion") {
                TextField("Address", text: $companionHost, prompt: Text(ServerDefaults.companionHost))
                TextField("Port", text: $companionPort, prompt: Text(String(ServerDefaults.companionPort)))
                Text("Leave blank to use the defaults shown in grey.")
                    .font(.caption).foregroundStyle(.secondary)
            }

            Section("Data") {
                Button("Show Data Folder in Finder") {
                    AppPaths.ensureDirectories()
                    NSWorkspace.shared.open(AppPaths.applicationSupport)
                }
                Text("Announcements and plan assignments are saved here.")
                    .font(.caption).foregroundStyle(.secondary)
            }

            if let message {
                Text(message).foregroundStyle(messageIsError ? .red : .green)
                    .fixedSize(horizontal: false, vertical: true)
            }

            HStack {
                Spacer()
                Button("Save") { save(restart: false) }
                Button("Save & Restart Server") { save(restart: true) }
                    .keyboardShortcut(.defaultAction)
            }
        }
        .formStyle(.grouped)
        .frame(width: 480)
        .padding(.bottom, 8)
    }

    private func save(restart: Bool) {
        do {
            let id = clientID.trimmingCharacters(in: .whitespacesAndNewlines)
            let secret = token.trimmingCharacters(in: .whitespacesAndNewlines)
            if !id.isEmpty { try CredentialStore.save(id, for: .clientID) }
            if !secret.isEmpty { try CredentialStore.save(secret, for: .personalAccessToken) }
            clientID = ""
            token = ""
            hasClientID = CredentialStore.hasValue(.clientID)
            hasToken = CredentialStore.hasValue(.personalAccessToken)
            messageIsError = false
            message = "Saved."
            if restart {
                Task {
                    let server = model.server
                    if server.state == .running { await server.restart() } else { await server.start() }
                }
            } else if model.server.state == .running {
                message = "Saved. Restart the server for changes to take effect."
            }
        } catch {
            messageIsError = true
            message = error.localizedDescription
        }
    }
}
