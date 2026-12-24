import SwiftUI
import Combine
import AVControlCore
import AVControlUpdates

/// Owns the long-lived objects and re-publishes their changes so SwiftUI
/// views (including the menu bar icon) update when the server state changes.
@MainActor
final class AppModel: ObservableObject {
    static let shared = AppModel()

    let logStore: LogStore
    let server: ServerProcessManager
    let network: NetworkMonitor
    let updates: UpdateManager
    /// Devices plugged into this Mac.
    let devices = DeviceHost()
    let advertiser = ServerAdvertiser(port: AppPaths.serverPort)
    private var devicesStarted = false
    private var cancellables = Set<AnyCancellable>()

    private init() {
        AppPaths.ensureDirectories()
        let store = LogStore()
        store.enableFileLogging()
        logStore = store
        server = ServerProcessManager(logStore: store) { try ServerConfigurationBuilder.build() }
        network = NetworkMonitor()
        updates = UpdateManager()

        server.objectWillChange.sink { [weak self] _ in self?.objectWillChange.send() }.store(in: &cancellables)
        network.objectWillChange.sink { [weak self] _ in self?.objectWillChange.send() }.store(in: &cancellables)
        devices.objectWillChange.sink { [weak self] _ in self?.objectWillChange.send() }.store(in: &cancellables)
        updates.objectWillChange.sink { [weak self] _ in self?.objectWillChange.send() }.store(in: &cancellables)
    }

    /// At launch, and when Configuration changes which room this Mac runs.
    func roomChanged() {
        let room = Room.current()
        advertiser.start(name: room == .kids ? room.title : "")
        // The Kids Room has no ATEM or sound meter, so its server has nowhere for them.
        if room == .auditorium { startDevices() }
    }

    /// The app's own devices reach its server like any other Mac's do.
    private func startDevices() {
        guard !devicesStarted else { return }
        devicesStarted = true
        let name = Host.current().localizedName ?? "Control Server"
        devices.start(DeviceLink.Target(
            server: URL(string: "http://127.0.0.1:\(AppPaths.serverPort)/")!,
            headers: ["X-AVControl-Token": LiveFeed.token,
                      "X-AVControl-Name": name.addingPercentEncoding(withAllowedCharacters: .alphanumerics) ?? "Mac"]))
    }

    var menuBarSymbol: String {
        switch server.state {
        case .running: return "antenna.radiowaves.left.and.right"
        case .starting, .stopping: return "arrow.triangle.2.circlepath"
        case .stopped: return "antenna.radiowaves.left.and.right.slash"
        case .failed: return "exclamationmark.triangle.fill"
        }
    }

    var serverURL: String? {
        guard let address = network.address else { return nil }
        return "http://\(address.ip):\(AppPaths.serverPort)"
    }
}
