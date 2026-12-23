import AVControlCore
import Combine
import Foundation

/// Lets Control Server use the devices plugged into this Mac. The server gives
/// this Mac its own key once, after the PIN if there is one.
@MainActor
final class DeviceSharing: ObservableObject {
    enum Step: Equatable { case idle, asking, needsPIN, failed(String) }

    @Published private(set) var isOn = UserDefaults.standard.bool(forKey: "shareDevices")
    @Published private(set) var step: Step = .idle
    /// False until this Mac's owner has opened the Devices window once.
    @Published private(set) var isKnown = UserDefaults.standard.bool(forKey: "devicesSeen")
    let host = DeviceHost()
    let watcher = MeterWatcher()

    private var server: URL?
    private var cancellables = Set<AnyCancellable>()

    init() {
        host.objectWillChange.sink { [weak self] _ in self?.objectWillChange.send() }.store(in: &cancellables)
        watcher.objectWillChange.sink { [weak self] _ in self?.objectWillChange.send() }.store(in: &cancellables)
        // Removed on the Devices page: this Mac has to be let in again.
        host.$link.removeDuplicates().filter { $0 == .refused }.sink { [weak self] _ in
            guard let self = self else { return }
            self.key = nil
            self.step = .needsPIN
        }.store(in: &cancellables)
    }

    func seen() {
        isKnown = true
        UserDefaults.standard.set(true, forKey: "devicesSeen")
    }

    func serverChanged(to url: URL) {
        guard url != server else { return }
        server = url
        apply()
    }

    func turn(on: Bool) {
        isOn = on
        UserDefaults.standard.set(on, forKey: "shareDevices")
        apply()
    }

    private func apply() {
        KeepAwake.apply(isOn)
        guard isOn else {
            step = .idle
            host.stop()
            watcher.start()
            return
        }
        watcher.stop()
        guard let server = server else { return }
        if let key = key {
            step = .idle
            host.start(DeviceLink.Target(server: server, headers: ["X-AVControl-Device": identifier, "X-AVControl-Key": key]))
        } else {
            host.stop()
            letIn(pin: nil)
        }
    }

    // MARK: - Being let in

    private var identifier: String {
        if let saved = UserDefaults.standard.string(forKey: "deviceID") { return saved }
        let new = UUID().uuidString
        UserDefaults.standard.set(new, forKey: "deviceID")
        return new
    }

    /// The key this server gave us.
    private var key: String? {
        get { server.flatMap { keys[$0.absoluteString] } }
        set {
            guard let server = server else { return }
            var all = keys
            all[server.absoluteString] = newValue
            UserDefaults.standard.set(all, forKey: "deviceKeys")
        }
    }
    private var keys: [String: String] { UserDefaults.standard.dictionary(forKey: "deviceKeys") as? [String: String] ?? [:] }

    /// `pressed`: someone clicked Continue, so an empty PIN needs an answer.
    func letIn(pin: String?, pressed: Bool = false) {
        guard let server = server, step != .asking else { return }
        step = .asking
        Task {
            do {
                var unlock = ""
                if let pin = pin {
                    let (status, reply) = try await post("api/pin", ["pin": pin], to: server)
                    guard status == 200 else {
                        step = .failed(reply["message"] as? String ?? "That PIN didn’t work.")
                        return
                    }
                    unlock = reply["unlock"] as? String ?? ""
                }
                let name = Host.current().localizedName ?? "Mac"
                let (status, reply) = try await post("api/devices/pair", ["id": identifier, "name": name], to: server, unlock: unlock)
                guard isOn, server == self.server else { step = .idle; return }
                if status == 200, let new = reply["key"] as? String {
                    key = new
                    apply()
                } else if status == 401 {
                    step = pin != nil ? .failed("The server didn’t accept that PIN.")
                        : pressed ? .failed("Type the PIN first. It’s the one the touchscreens ask for.") : .needsPIN
                } else if status == 404 || status == 405 {
                    step = .failed("Control Server needs an update first.")
                } else {
                    step = .failed(reply["message"] as? String ?? "The server said no.")
                }
            } catch {
                step = .failed("Can’t reach Control Server.")
                // Without a PIN to wait for, keep trying: it may still be starting.
                guard pin == nil else { return }
                try? await Task.sleep(nanoseconds: 5_000_000_000)
                if isOn, server == self.server, key == nil, step == .failed("Can’t reach Control Server.") { letIn(pin: nil) }
            }
        }
    }

    private func post(_ path: String, _ body: [String: String], to server: URL, unlock: String = "") async throws -> (Int, [String: Any]) {
        var request = URLRequest(url: server.appendingPathComponent(path), timeoutInterval: 8)
        request.httpMethod = "POST"
        request.httpBody = try JSONSerialization.data(withJSONObject: body)
        request.setValue("1", forHTTPHeaderField: "X-AVControl")
        request.setValue(unlock, forHTTPHeaderField: "X-AVControl-Unlock")
        let (data, response) = try await URLSession.shared.data(for: request)
        let reply = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
        return ((response as? HTTPURLResponse)?.statusCode ?? 0, reply)
    }
}
