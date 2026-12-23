import SwiftUI
import WebKit
import AVControlCore

@MainActor
struct ClientView: View {
    @EnvironmentObject private var model: ClientModel
    @Environment(\.openWindow) private var openWindow

    private let ground = Color(red: 0.094, green: 0.102, blue: 0.118)      // the pages' own background

    var body: some View {
        ZStack {
            ground.ignoresSafeArea()
            WebPage(web: model.web).opacity(model.phase == .open ? 1 : 0)
            switch model.phase {
            case .open: EmptyView()
            case .choosing: ServerPicker()
            case .connecting: ProgressView().controlSize(.large)
            case .unreachable: unreachable
            }
        }
        .overlay(alignment: .bottomTrailing) { notes.padding(20) }
        .preferredColorScheme(.dark)
    }

    private var unreachable: some View {
        VStack(spacing: 12) {
            Text("Can’t reach Control Server").font(.system(size: 30, weight: .bold))
            Text("Check that Control Server is open on its Mac and that this Mac is on the same network. This window reconnects by itself.")
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
                .frame(maxWidth: 440)
            if let server = model.server {
                Text(ServerAddress.label(for: server)).foregroundStyle(.secondary).textSelection(.enabled)
            }
            Button("Change Server…") { model.changeServer() }.controlSize(.large).padding(.top, 8)
        }
    }

    private var notes: some View {
        VStack(alignment: .trailing, spacing: 10) {
            if let version = model.updates.availableVersion {
                note("Version \(version) is ready", button: "Update…") { model.updates.checkNow() }
            }
            if model.phase == .open, model.sharing.watcher.isPluggedIn, !model.sharing.isKnown {
                note("A sound meter is plugged into this Mac", button: "Share It…") { openWindow(id: "devices") }
            }
            if let file = model.saved {
                note("Saved \(file.lastPathComponent)", button: "Show") { model.showSaved() }
            }
        }
    }

    private func note(_ text: String, button: String, action: @escaping () -> Void) -> some View {
        HStack(spacing: 14) {
            Text(text).lineLimit(1).truncationMode(.middle)
            Button(button, action: action)
        }
        .padding(.horizontal, 16).padding(.vertical, 11)
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 12))
        .frame(maxWidth: 520, alignment: .trailing)
    }
}

private struct WebPage: NSViewRepresentable {
    let web: WKWebView
    func makeNSView(context: Context) -> WKWebView { web }
    func updateNSView(_ view: WKWebView, context: Context) {}
}

@MainActor
private struct ServerPicker: View {
    @EnvironmentObject private var model: ClientModel
    @State private var address = ""
    @State private var problem = false

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("Choose your Control Server").font(.system(size: 30, weight: .bold))
            if model.browser.servers.isEmpty {
                HStack(spacing: 10) {
                    ProgressView().controlSize(.small)
                    Text("Looking on this network…").foregroundStyle(.secondary)
                }
            }
            ForEach(model.browser.servers) { found in
                Button { model.connect(to: found.url) } label: {
                    HStack {
                        Text(found.name).font(.title3.weight(.semibold))
                        Spacer()
                        Text(ServerAddress.label(for: found.url)).foregroundStyle(.secondary)
                    }
                    .padding(.vertical, 8)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                Divider()
            }
            Text("Or type its address, shown in the Control Server menu").foregroundStyle(.secondary).padding(.top, 6)
            HStack {
                TextField("192.168.0.100", text: $address).textFieldStyle(.roundedBorder).onSubmit(connect)
                Button("Connect", action: connect).disabled(address.isEmpty)
            }
            if problem { Text("That doesn’t look like an address.").foregroundStyle(.orange) }
            if model.server != nil { Button("Cancel") { model.cancelChange() }.buttonStyle(.link) }
        }
        .controlSize(.large)
        .frame(width: 440)
    }

    private func connect() {
        guard let url = ServerAddress.url(from: address) else { problem = true; return }
        problem = false
        model.connect(to: url)
    }
}
