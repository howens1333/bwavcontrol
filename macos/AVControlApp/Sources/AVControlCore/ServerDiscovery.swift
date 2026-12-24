import Foundation
import Combine

/// Control Server announces itself on the local network under this name, so AV
/// Control finds it without anyone typing an address.
public enum ServerService {
    public static let type = "_avcontrol._tcp."
}

public final class ServerAdvertiser {
    private let port: Int
    private var service: NetService?

    public init(port: Int) { self.port = port }

    /// Announces the server as `name`; "" uses this Mac's own name.
    public func start(name: String) {
        service?.stop()
        let new = NetService(domain: "", type: ServerService.type, name: name, port: Int32(port))
        new.publish()
        service = new
    }
}

/// A server address as a person would type it.
public enum ServerAddress {
    /// "192.168.0.100", "av.local:8080" or "http://…" become a base URL.
    /// The port is AVControl's own unless one is given.
    public static func url(from text: String) -> URL? {
        var text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !text.contains(where: \.isWhitespace) else { return nil }
        if !text.contains("://") { text = "http://" + text }
        guard let parts = URLComponents(string: text), let host = parts.host, !host.isEmpty,
              parts.scheme == "http" || parts.scheme == "https",
              parts.user == nil, parts.password == nil else { return nil }
        var base = URLComponents()
        base.scheme = parts.scheme
        base.host = host
        base.port = parts.port ?? (parts.scheme == "https" ? nil : AppPaths.serverPort)
        base.path = "/"
        return base.url
    }

    /// Whether two addresses are the same computer. Macs announce names like
    /// "Booth-Mac.local", and web pages always report them in lower case.
    public static func sameHost(_ one: URL?, _ other: URL?) -> Bool {
        func plain(_ url: URL?) -> String? {
            guard var host = url?.host?.lowercased() else { return nil }
            if host.hasSuffix(".") { host.removeLast() }
            return host
        }
        guard let host = plain(one) else { return false }
        return host == plain(other)
    }

    /// "192.168.0.100:8080", for showing to people.
    public static func label(for url: URL) -> String {
        (url.host ?? "") + (url.port.map { ":\($0)" } ?? "")
    }
}

public struct FoundServer: Identifiable, Equatable {
    public let name: String
    public let url: URL
    public var id: String { url.absoluteString }
}

/// Lists the Control Servers on this network. Uses each server's .local name, which
/// keeps working if the router gives that Mac a new IP address.
@MainActor
public final class ServerBrowser: NSObject, ObservableObject {
    @Published public private(set) var servers: [FoundServer] = []
    private let browser = NetServiceBrowser()
    private var resolving: [NetService] = []

    public override init() {
        super.init()
        browser.delegate = self
    }

    public func start() { browser.searchForServices(ofType: ServerService.type, inDomain: "local.") }

    private func add(_ service: NetService) {
        guard var host = service.hostName else { return }
        if host.hasSuffix(".") { host.removeLast() }
        guard let url = ServerAddress.url(from: "\(host):\(service.port)") else { return }
        servers.removeAll { $0.name == service.name || $0.url == url }
        servers.append(FoundServer(name: service.name, url: url))
        resolving.removeAll { $0 === service }
    }
}

// Both delegates are called on the main run loop, where the search was started.
extension ServerBrowser: NetServiceBrowserDelegate, NetServiceDelegate {
    nonisolated public func netServiceBrowser(_ browser: NetServiceBrowser, didFind service: NetService, moreComing: Bool) {
        MainActor.assumeIsolated {
            resolving.append(service)
            service.delegate = self
            service.resolve(withTimeout: 10)
        }
    }

    nonisolated public func netServiceBrowser(_ browser: NetServiceBrowser, didRemove service: NetService, moreComing: Bool) {
        MainActor.assumeIsolated { servers.removeAll { $0.name == service.name } }
    }

    nonisolated public func netServiceDidResolveAddress(_ sender: NetService) {
        MainActor.assumeIsolated { add(sender) }
    }

    nonisolated public func netService(_ sender: NetService, didNotResolve errorDict: [String: NSNumber]) {
        MainActor.assumeIsolated { resolving.removeAll { $0 === sender } }
    }
}
