import Foundation
import Network

/// One connection to Control Server that carries this Mac's devices up and
/// requests down (devices.py explains the messages).
///
/// It keeps itself alive: call `beat()` every 2 seconds and it connects,
/// notices a dead connection, and tries again. Everything runs on `queue`.
public final class DeviceLink: @unchecked Sendable {
    public struct Target: Equatable, Sendable {
        public let server: URL
        public let headers: [String: String]
        public init(server: URL, headers: [String: String]) {
            self.server = server
            self.headers = headers
        }
    }

    public enum State: Equatable, Sendable { case off, connecting, connected, refused }

    public let queue = DispatchQueue(label: "app.bwavcontrol.device-link")
    /// Called on `queue`.
    public var onState: (@Sendable (State) -> Void)?
    public var onRequest: (@Sendable ([String: Any]) -> Void)?

    private var target: Target?
    private var state: State = .off
    private var connection: NWConnection?
    private var pending = 0             // sends the network hasn't taken yet
    private var received = Data()
    private var headDone = false
    private var heard = Date.distantPast

    public init() {}

    /// nil disconnects.
    public func setTarget(_ new: Target?) {
        queue.async {
            guard new != self.target else { return }
            self.target = new
            self.disconnect()
            self.set(new == nil ? .off : .connecting)
            self.connect()
        }
    }

    public func beat() {
        queue.async {
            // Our beats are answered, so silence means the server is gone.
            if self.connection != nil, Date().timeIntervalSince(self.heard) > 8 { self.disconnect() }
            self.connect()
            self.say(["beat": true])
        }
    }

    /// Call on `queue`. Dropped while not connected.
    public func say(_ message: [String: Any]) {
        guard pending < 20, let body = try? JSONSerialization.data(withJSONObject: message) else { return }
        send(Self.message("J", body))
    }

    /// Call on `queue`. True when a frame would go out now instead of piling up.
    public var wantsFrame: Bool { state == .connected && pending == 0 }
    public func frame(_ jpeg: Data) { send(Self.message("F", jpeg)) }

    /// Type byte, 4-byte big-endian length, payload.
    public static func message(_ type: Character, _ payload: Data) -> Data {
        var data = Data(String(type).utf8)
        var length = UInt32(payload.count).bigEndian
        withUnsafeBytes(of: &length) { data.append(contentsOf: $0) }
        data.append(payload)
        return data
    }

    /// What asks the server for the connection.
    public static func request(for target: Target) -> Data {
        var head = "POST /api/devices/link HTTP/1.1\r\nHost: \(target.server.host ?? "server")\r\n"
        for (name, value) in target.headers.sorted(by: { $0.key < $1.key }) {
            head += "\(name): \(value.filter { $0 != "\r" && $0 != "\n" && $0 != "\r\n" })\r\n"
        }
        return Data((head + "\r\n").utf8)
    }

    // MARK: - Connection

    private func set(_ new: State) {
        guard new != state else { return }
        state = new
        onState?(new)
    }

    private func connect() {
        // Once refused, ask again only now and then.
        guard connection == nil, state != .refused || Date().timeIntervalSince(heard) > 30, let target = target, let host = target.server.host else { return }
        let secure = target.server.scheme == "https"
        guard let port = NWEndpoint.Port(rawValue: UInt16(target.server.port ?? (secure ? 443 : 80))) else { return }
        let new = NWConnection(host: NWEndpoint.Host(host), port: port, using: secure ? .tls : .tcp)
        connection = new
        pending = 0
        received = Data()
        headDone = false
        heard = Date()
        new.stateUpdateHandler = { [weak self, weak new] state in
            guard let self = self, let new = new, self.connection === new else { return }
            switch state {
            case .ready:
                self.receive(on: new)
                new.send(content: Self.request(for: target), completion: .contentProcessed { _ in })
            case .waiting, .failed, .cancelled:
                self.disconnect()       // not there; the next beat tries again
            default:
                break
            }
        }
        new.start(queue: queue)
    }

    private func disconnect() {
        let old = connection
        connection = nil
        pending = 0
        old?.cancel()
        if target != nil, state != .refused { set(.connecting) }
    }

    private func send(_ data: Data) {
        guard state == .connected, let connection = connection else { return }
        pending += 1
        connection.send(content: data, completion: .contentProcessed { [weak self, weak connection] error in
            guard let self = self, let connection = connection, self.connection === connection else { return }
            self.pending -= 1
            if error != nil { self.disconnect() }
        })
    }

    private func receive(on connection: NWConnection) {
        connection.receive(minimumIncompleteLength: 1, maximumLength: 65536) { [weak self, weak connection] data, _, done, error in
            guard let self = self, let connection = connection, self.connection === connection else { return }
            if let data = data, !data.isEmpty {
                self.heard = Date()
                self.received.append(data)
                self.read()
            }
            guard self.connection === connection else { return }
            if done || error != nil || self.received.count > 1 << 20 { self.disconnect(); return }
            self.receive(on: connection)
        }
    }

    private func read() {
        if !headDone {
            guard let end = received.range(of: Data("\r\n\r\n".utf8)) else { return }
            let status = String(decoding: received[..<end.lowerBound], as: UTF8.self).split(separator: " ").dropFirst().first
            received = Data(received[end.upperBound...])
            headDone = true
            switch status {
            case "200": set(.connected)
            case "401", "403": set(.refused); disconnect(); return
            default: disconnect(); return      // an older server, or not ours
            }
        }
        while let end = received.firstIndex(of: 10) {
            let line = Data(received[received.startIndex..<end])
            received = Data(received[received.index(after: end)...])
            if let request = (try? JSONSerialization.jsonObject(with: line)) as? [String: Any] { onRequest?(request) }
        }
    }
}
