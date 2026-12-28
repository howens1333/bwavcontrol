import AppKit
import AVControlCore
import Combine
import Foundation
import UserNotifications

/// Shows calls for help from the Kids Room as macOS notifications, if this Mac
/// is switched on for them on the server's Devices page. Works while Control is
/// open, even with its window closed or behind others.
@MainActor
final class KidsCalls: NSObject, ObservableObject {
    enum Permission { case unknown, allowed, blocked }

    /// Whether the server sends this Mac calls.
    @Published private(set) var isOn = false
    @Published private(set) var permission: Permission = .unknown

    let identifier: String
    let name = Host.current().localizedName ?? "Mac"

    private var server: URL?
    private var loop: Task<Void, Never>?
    private var showing: String?
    private static let category = "kids-call", answer = "on-it"

    private struct Reply: Decodable {
        struct Call: Decodable { let id: String; let reason: String; let test: Bool }
        let on: Bool
        let every: Double
        let call: Call?
    }

    init(identifier: String) {
        self.identifier = identifier
        super.init()
    }

    /// The web pages use this too, so the app and its pages are one screen to the server.
    var pageScript: String {
        let data = (try? JSONSerialization.data(withJSONObject: ["id": identifier, "name": name])) ?? Data("{}".utf8)
        return "window.AVDevice = " + String(decoding: data, as: UTF8.self) + ";"
    }

    func start() {
        let center = UNUserNotificationCenter.current()
        center.delegate = self
        center.setNotificationCategories([UNNotificationCategory(
            identifier: Self.category,
            actions: [UNNotificationAction(identifier: Self.answer, title: "On it", options: [])],
            intentIdentifiers: [], options: [])])
    }

    func serverChanged(to url: URL) {
        guard url != server else { return }
        server = url
        clear()
        loop?.cancel()
        loop = Task { [weak self] in
            while !Task.isCancelled {
                let wait = await self?.look() ?? 60
                try? await Task.sleep(nanoseconds: UInt64(wait * 1_000_000_000))
            }
        }
    }

    // MARK: - Asking the server

    /// Returns how long to wait before asking again.
    private func look() async -> Double {
        guard let server, var parts = URLComponents(url: server, resolvingAgainstBaseURL: false) else { return 60 }
        parts.path = "/api/calls"
        parts.queryItems = [URLQueryItem(name: "app", value: identifier), URLQueryItem(name: "name", value: name)]
        guard let url = parts.url else { return 60 }
        let request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 8)
        guard let (data, response) = try? await URLSession.shared.data(for: request) else { return 5 }
        guard !Task.isCancelled, self.server == server else { return 5 }
        // An older server, or the Kids Room's own, has no calls to show.
        guard (response as? HTTPURLResponse)?.statusCode == 200, let reply = try? JSONDecoder().decode(Reply.self, from: data) else {
            if isOn { isOn = false }
            clear()
            return 30
        }
        if reply.on != isOn {
            isOn = reply.on
            if isOn { await askPermission() }
        } else if isOn, permission != .allowed {
            await checkPermission()
        }
        if let call = reply.call { show(call) } else { clear() }
        return min(max(reply.every, 1), 60)
    }

    private func show(_ call: Reply.Call) {
        guard call.id != showing else { return }
        clear()
        showing = call.id
        let content = UNMutableNotificationContent()
        content.title = call.test ? "Test call from the Kids Room" : "Kids Room needs help"
        content.body = call.reason
        content.sound = .default
        content.categoryIdentifier = Self.category
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: call.id, content: content, trigger: nil))
        // Bounces the Dock icon until Control is clicked, in case notifications are off.
        NSApp.requestUserAttention(.criticalRequest)
    }

    private func clear() {
        guard let old = showing else { return }
        showing = nil
        let center = UNUserNotificationCenter.current()
        center.removeDeliveredNotifications(withIdentifiers: [old])
        center.removePendingNotificationRequests(withIdentifiers: [old])
    }

    private func onIt(_ id: String) async {
        guard let server, let url = URL(string: "/api/calls/answer", relativeTo: server) else { return }
        var request = URLRequest(url: url, timeoutInterval: 8)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("1", forHTTPHeaderField: "X-AVControl")
        request.httpBody = try? JSONSerialization.data(withJSONObject: ["id": id, "app": identifier])
        for _ in 0..<3 {
            if let (_, response) = try? await URLSession.shared.data(for: request),
               (response as? HTTPURLResponse)?.statusCode == 200 { return }
            try? await Task.sleep(nanoseconds: 2_000_000_000)
        }
        // It never got through, so the call is still waiting: say so again.
        showing = nil
    }

    // MARK: - Permission

    private func askPermission() async {
        _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound])
        await checkPermission()
    }

    func checkPermission() async {
        let status = await UNUserNotificationCenter.current().notificationSettings().authorizationStatus
        let now: Permission = status == .authorized || status == .provisional ? .allowed : status == .denied ? .blocked : .unknown
        if now != permission { permission = now }
    }
}

extension KidsCalls: UNUserNotificationCenterDelegate {
    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                            withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        completionHandler([.banner, .list, .sound])
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                            withCompletionHandler completionHandler: @escaping () -> Void) {
        let id = response.notification.request.identifier, answered = response.actionIdentifier == "on-it"
        Task { @MainActor in
            if answered { await self.onIt(id) } else { NSApp.activate(ignoringOtherApps: true) }
        }
        completionHandler()
    }
}
