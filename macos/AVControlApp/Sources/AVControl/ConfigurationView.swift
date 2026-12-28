import SwiftUI
import AppKit
import AVControlCore

/// Planning Center credentials (stored in a private file; never displayed) and
/// optional Companion address overrides.
@MainActor
struct ConfigurationView: View {
    @EnvironmentObject private var model: AppModel
    @State private var room = Room.current()        // takes effect only on Save
    @AppStorage(SettingsKey.companionHost) private var companionHost = ""
    @AppStorage(SettingsKey.companionPort) private var companionPort = ""
    @AppStorage(SettingsKey.reaperHost) private var reaperHost = ""
    @AppStorage(SettingsKey.guidesFolder) private var guidesFolder = ""
    @State private var moreFolders = GuidesFolder.load()
    @State private var mics = Mic.load()
    @State private var editingMics = false
    @AppStorage(SettingsKey.welcomeMinutes) private var welcomeMinutes = 0
    @AppStorage(SettingsKey.welcomeTitle) private var welcomeTitle = ""

    @State private var clientID = ""
    @State private var token = ""
    @State private var hasClientID = CredentialStore.hasValue(.clientID)
    @State private var hasToken = CredentialStore.hasValue(.personalAccessToken)
    @State private var pin = ""
    @State private var hasPIN = CredentialStore.hasValue(.controlPIN)
    @State private var message: String?
    @State private var messageIsError = false

    var body: some View {
        Form {
            Section("This server") {
                Picker("Runs", selection: $room) {
                    ForEach(Room.allCases) { Text($0.title).tag($0) }
                }
                Text(room == .kids
                     ? "One touchscreen, the XR12, the TV and the Apple TV. Set those up in Room Settings, in the menu. Needs a PIN."
                     : "The booth, the services and everything downstairs.")
                    .font(.caption).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }

            if room == .auditorium {
                Section("Planning Center") {
                    TextField("Client ID (Application ID)", text: $clientID,
                              prompt: Text(hasClientID ? "Saved — leave blank to keep" : "Required"))
                    SecureField("Personal Access Token (Secret)", text: $token,
                                prompt: Text(hasToken ? "Saved — leave blank to keep" : "Required"))
                    Text("Saved in a private file only your Mac user account can read (not in the app or the repository). Never shown here or logged.")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }

            Section("Touchscreen PIN") {
                SecureField("PIN (4 to 8 digits)", text: $pin,
                            prompt: Text(hasPIN ? "Saved — leave blank to keep" : "Off"))
                Text(room == .kids
                     ? "Needed for Admin and Room Settings, which lock again after 5 minutes. Volunteers never need it."
                     : "Asked every time for whole-system power, and once every 12 hours on each device to change guides or let in a Mac. Nothing else needs it.")
                    .font(.caption).foregroundStyle(.secondary)
                if hasPIN {
                    Button("Remove PIN") {
                        CredentialStore.delete(.controlPIN)
                        hasPIN = false
                        messageIsError = false
                        message = "PIN removed. Restart the server for changes to take effect."
                    }
                }
            }

            if room == .auditorium {
                Section("Welcome screen") {
                    Picker("Show after no touches for", selection: $welcomeMinutes) {
                        Text("Off").tag(0)
                        Text("15 minutes").tag(15)
                        Text("30 minutes").tag(30)
                        Text("1 hour").tag(60)
                        Text("2 hours").tag(120)
                    }
                    TextField("Message", text: $welcomeTitle, prompt: Text("Welcome to Crosspoint"))
                    Text("Tapping the logo on any page shows it right away. It never appears by itself on Cameras.")
                        .font(.caption).foregroundStyle(.secondary)
                }

                Section("Mics") {
                    Text(mics.map(\.name).filter { !$0.isEmpty }.joined(separator: ", "))
                        .fixedSize(horizontal: false, vertical: true)
                    Button("Edit Mics…") { editingMics = true }
                    Text("These are the buttons on Today's Plan. Removing one here keeps it on services where it's already assigned.")
                        .font(.caption).foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }

            Section("Companion") {
                TextField("Address", text: $companionHost, prompt: Text(room.companionHost))
                TextField("Port", text: $companionPort, prompt: Text(String(ServerDefaults.companionPort)))
                Text("Leave blank to use the defaults shown in grey.")
                    .font(.caption).foregroundStyle(.secondary)
            }

            if room == .auditorium {
                Section("Reaper") {
                    TextField("Reaper Mac address", text: $reaperHost, prompt: Text("This Mac"))
                    Text("Usually blank: any Mac that shares its devices with Control is found by itself. Only for a Mac running its own Control Server, with the same PIN.")
                        .font(.caption).foregroundStyle(.secondary)
                }

                Section("Guides") {
                    LabeledContent("Folder", value: guidesFolder.isEmpty ? "None" : (guidesFolder as NSString).abbreviatingWithTildeInPath)
                    HStack {
                        Button("Choose Folder…", action: chooseGuidesFolder)
                        if !guidesFolder.isEmpty { Button("Stop Using It") { guidesFolder = "" } }
                    }
                    ForEach($moreFolders) { $folder in
                        HStack {
                            TextField("Tab name", text: $folder.name, prompt: Text((folder.path as NSString).lastPathComponent))
                            Button("Remove") { moreFolders.removeAll { $0.path == folder.path } }
                        }
                        Text((folder.path as NSString).abbreviatingWithTildeInPath)
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    Button("Add Another Folder…", action: addGuidesFolder)
                    Text("PDFs in these folders appear on the Guides page, with each subfolder as a section. Folders you add, such as Training, get their own tab. They can be OneDrive folders: in Finder, set them to Always Keep on This Device. Everyone on the network can read what's in them. Nothing in them is ever changed.")
                        .font(.caption).foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }

            Section("Data") {
                Button("Show Data Folder in Finder") {
                    AppPaths.ensureDirectories()
                    NSWorkspace.shared.open(AppPaths.applicationSupport)
                }
                Text("Announcements, plan assignments, guides and sound level recordings are saved here.")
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
        .onChange(of: room) { _ in
            messageIsError = false
            message = room == Room.current() ? nil : "Click Save & Restart Server to make this Mac run the \(room.title)."
        }
        .onChange(of: moreFolders) { GuidesFolder.save($0) }
        .onChange(of: mics) { Mic.save($0) }
        .sheet(isPresented: $editingMics) { MicsEditor(mics: $mics) }
        .frame(width: 480)
        .padding(.bottom, 8)
    }

    private func chooseGuidesFolder() {
        if let path = chooseFolder("Choose the folder that holds the guides.") { guidesFolder = path }
    }

    private func addGuidesFolder() {
        guard let path = chooseFolder("Choose a folder of PDFs to show as its own tab."),
              path != guidesFolder, !moreFolders.contains(where: { $0.path == path }) else { return }
        moreFolders.append(GuidesFolder(path: path))
    }

    private func chooseFolder(_ message: String) -> String? {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.prompt = "Use This Folder"
        panel.message = message
        return panel.runModal() == .OK ? panel.url?.path : nil
    }

    private func save(restart: Bool) {
        do {
            let id = clientID.trimmingCharacters(in: .whitespacesAndNewlines)
            let secret = token.trimmingCharacters(in: .whitespacesAndNewlines)
            let newPIN = pin.trimmingCharacters(in: .whitespacesAndNewlines)
            guard newPIN.isEmpty || newPIN.range(of: "^[0-9]{4,8}$", options: .regularExpression) != nil else {
                messageIsError = true
                message = "The PIN must be 4 to 8 digits."
                return
            }
            if room != Room.current() {
                UserDefaults.standard.set(room.rawValue, forKey: SettingsKey.room)
                model.roomChanged()
            }
            if !newPIN.isEmpty { try CredentialStore.save(newPIN, for: .controlPIN) }
            if !id.isEmpty { try CredentialStore.save(id, for: .clientID) }
            if !secret.isEmpty { try CredentialStore.save(secret, for: .personalAccessToken) }
            clientID = ""
            token = ""
            pin = ""
            hasPIN = CredentialStore.hasValue(.controlPIN)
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
