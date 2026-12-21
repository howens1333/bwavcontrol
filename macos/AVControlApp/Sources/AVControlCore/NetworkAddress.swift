import Foundation
import Darwin
import SystemConfiguration
import Combine

public struct LANAddress: Equatable {
    public let interface: String
    public let ip: String
    public init(interface: String, ip: String) {
        self.interface = interface
        self.ip = ip
    }
}

/// Finds the address other devices on the LAN should use to reach this Mac.
public enum NetworkAddress {

    public static func current() -> LANAddress? {
        choose(from: ipv4Interfaces(), primaryInterface: primaryInterfaceName())
    }

    /// Pure selection logic (unit tested). Prefers the interface macOS says
    /// carries the default route; otherwise the best-looking Ethernet/Wi-Fi
    /// interface with a private address. Never returns loopback, link-local,
    /// VPN tunnels, AirDrop/AWDL, bridges or virtual-machine adapters.
    public static func choose(from candidates: [LANAddress], primaryInterface: String?) -> LANAddress? {
        let usable = candidates.filter(isUsable)
        if let primary = primaryInterface, let match = usable.first(where: { $0.interface == primary }) {
            return match
        }
        return usable.sorted { rank($0) < rank($1) }.first
    }

    static let blockedPrefixes = ["lo", "utun", "awdl", "llw", "bridge", "gif", "stf", "ap",
                                  "anpi", "vmnet", "vboxnet", "docker", "veth", "ipsec", "ppp", "feth"]

    static func isUsable(_ address: LANAddress) -> Bool {
        if address.ip.hasPrefix("127.") || address.ip.hasPrefix("169.254.") || address.ip == "0.0.0.0" {
            return false
        }
        return !blockedPrefixes.contains { address.interface.hasPrefix($0) }
    }

    static func isPrivate(_ ip: String) -> Bool {
        if ip.hasPrefix("10.") || ip.hasPrefix("192.168.") { return true }
        let parts = ip.split(separator: ".")
        if parts.count == 4, parts[0] == "172", let second = Int(parts[1]), (16...31).contains(second) {
            return true
        }
        return false
    }

    static func rank(_ address: LANAddress) -> Int {
        var score = 100
        if address.interface.hasPrefix("en") {
            score = 1 + (Int(address.interface.dropFirst(2)) ?? 50)
        }
        if !isPrivate(address.ip) { score += 50 }
        return score
    }

    static func primaryInterfaceName() -> String? {
        guard let store = SCDynamicStoreCreate(nil, "AVControl" as CFString, nil, nil),
              let value = SCDynamicStoreCopyValue(store, "State:/Network/Global/IPv4" as CFString),
              let dictionary = value as? [String: Any] else { return nil }
        return dictionary["PrimaryInterface"] as? String
    }

    static func ipv4Interfaces() -> [LANAddress] {
        var result: [LANAddress] = []
        var list: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&list) == 0, let first = list else { return [] }
        defer { freeifaddrs(list) }

        var cursor: UnsafeMutablePointer<ifaddrs>? = first
        while let current = cursor {
            defer { cursor = current.pointee.ifa_next }
            let flags = Int32(current.pointee.ifa_flags)
            guard (flags & IFF_UP) != 0, (flags & IFF_RUNNING) != 0, (flags & IFF_LOOPBACK) == 0 else { continue }
            guard let sockaddrPointer = current.pointee.ifa_addr,
                  sockaddrPointer.pointee.sa_family == sa_family_t(AF_INET) else { continue }

            var host = [CChar](repeating: 0, count: Int(NI_MAXHOST))
            let status = getnameinfo(sockaddrPointer, socklen_t(sockaddrPointer.pointee.sa_len),
                                     &host, socklen_t(host.count), nil, 0, NI_NUMERICHOST)
            guard status == 0 else { continue }
            result.append(LANAddress(interface: String(cString: current.pointee.ifa_name),
                                     ip: String(cString: host)))
        }
        return result
    }
}

/// Re-checks the LAN address periodically so the menu never shows a stale IP.
@MainActor
public final class NetworkMonitor: ObservableObject {
    @Published public private(set) var address: LANAddress?
    private var task: Task<Void, Never>?

    public init() {
        address = NetworkAddress.current()
        task = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 5_000_000_000)
                self?.refresh()
            }
        }
    }


    public func refresh() {
        let latest = NetworkAddress.current()
        if latest != address { address = latest }
    }
}
