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
    let programFeed: ProgramFeed
    let advertiser = ServerAdvertiser(port: AppPaths.serverPort)
    private var cancellables = Set<AnyCancellable>()

    private init() {
        AppPaths.ensureDirectories()
        let store = LogStore()
        store.enableFileLogging()
        logStore = store
        server = ServerProcessManager(logStore: store) { try ServerConfigurationBuilder.build() }
        network = NetworkMonitor()
        updates = UpdateManager()
        programFeed = ProgramFeed()

        server.objectWillChange.sink { [weak self] _ in self?.objectWillChange.send() }.store(in: &cancellables)
        network.objectWillChange.sink { [weak self] _ in self?.objectWillChange.send() }.store(in: &cancellables)
        programFeed.objectWillChange.sink { [weak self] _ in self?.objectWillChange.send() }.store(in: &cancellables)
        updates.objectWillChange.sink { [weak self] _ in self?.objectWillChange.send() }.store(in: &cancellables)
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
