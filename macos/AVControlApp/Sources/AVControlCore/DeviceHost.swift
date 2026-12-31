import AppKit
import Combine
import Foundation
import SoundMeter

/// The devices plugged into this Mac, sent to Control Server: the CM170 sound
/// meter, the ATEM's USB video, and REAPER. Used by both apps, so it makes no
/// difference which Mac a device is plugged into.
@MainActor
public final class DeviceHost: ObservableObject {
    /// The same words devices.py and spl.py use.
    public enum Meter: String {
        case live, connecting, disconnected, notResponding, accessDenied, error
        case busy       // the old CM170 Meter app has it open

        public var title: String {
            switch self {
            case .live: return "Live"
            case .connecting: return "Connecting…"
            case .disconnected: return "Not plugged in"
            case .notResponding: return "Not answering. Plug it straight into the Mac"
            case .accessDenied: return "Blocked by macOS"
            case .error: return "Can’t be opened"
            case .busy: return "Quit the old CM170 app to use it here"
            }
        }
    }

    @Published public private(set) var link: DeviceLink.State = .off
    @Published public private(set) var meter: Meter = .disconnected
    @Published public private(set) var level: String?
    @Published public private(set) var program: ProgramFeed.Status = .starting
    @Published public private(set) var reaper = Reaper.state

    private let connection = DeviceLink()
    private let feed: ProgramFeed
    private var monitor: MeterMonitor?
    private var timer: Timer?
    private var target: DeviceLink.Target?
    private var cancellables = Set<AnyCancellable>()

    private static let oldApps = ["local.cm170meter", "com.howens1333.cm170monitor"]     // CM170 Meter, CM170 Monitor
    private let simulated = ProcessInfo.processInfo.environment["AVCONTROL_SIMULATE_METER"] == "1"

    public init() {
        feed = ProgramFeed(link: connection)
        feed.$summary.sink { [weak self] in self?.program = $0 }.store(in: &cancellables)
        connection.onState = { @Sendable [weak self] state in
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.linkChanged(state) } }
        }
        connection.onRequest = { @Sendable [weak self] request in
            guard request["do"] as? String == "restart-reaper", let id = request["id"] as? String else { return }
            Task { @MainActor in
                let (status, message) = await Reaper.restart()
                self?.say(["answer": id, "status": status, "message": message])
            }
        }
    }

    public func start(_ new: DeviceLink.Target) {
        target = new
        connection.setTarget(new)
        guard timer == nil else { return }
        feed.start()
        tick()
        timer = Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.tick() }
        }
    }

    public func stop() {
        timer?.invalidate()
        timer = nil
        target = nil
        feed.stop()
        stopMeter()
        meter = .disconnected
        connection.setTarget(nil)
    }

    private func say(_ message: [String: Any]) {
        connection.queue.async { [connection] in connection.say(message) }
    }

    private func linkChanged(_ state: DeviceLink.State) {
        link = state
        guard state == .connected else { return }
        report()
        if let target = target { OldRecordings.send(to: target) }
    }

    private func tick() {
        reaper = Reaper.state
        // Two apps talking to the meter at once would garble both.
        if !simulated, Self.oldApps.contains(where: { !NSRunningApplication.runningApplications(withBundleIdentifier: $0).isEmpty }) {
            stopMeter()
            meter = .busy
        } else if monitor == nil {
            startMeter()
        }
        report()
        connection.beat()
    }

    private func report() {
        var message: [String: Any] = ["reaper": reaper.rawValue, "app": "\(AppInfo.name) \(AppInfo.version)"]
        // Live readings are sent as they come; this covers everything else.
        if meter != .live { message["meter"] = ["status": meter.rawValue] }
        say(message)
    }

    // MARK: - Sound meter

    private func startMeter() {
        let new = MeterMonitor(provider: simulated ? SimulatedMeterProvider() : IOHIDDeviceProvider())
        let connection = self.connection, simulated = self.simulated
        new.onReading = { @Sendable reading in
            let values: [String: Any] = [
                "status": "live", "db": reading.decibels, "weighting": reading.frequencyWeighting.rawValue,
                "speed": reading.timeWeighting.rawValue, "over": reading.isOverRange, "under": reading.isUnderRange,
                "simulated": simulated]
            connection.queue.async { connection.say(["meter": values]) }
        }
        new.onStateChange = { @Sendable [weak self, weak new] state in
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard let self = self, let new = new, self.monitor === new else { return }
                    self.meterChanged(state)
                }
            }
        }
        monitor = new
        new.start()
    }

    private func stopMeter() {
        guard let old = monitor else { return }
        monitor = nil
        level = nil
        old.stop()
    }

    private func meterChanged(_ state: MeterState) {
        let was = meter
        level = nil
        switch state {
        case .live(let reading):
            meter = .live
            level = String(format: "%.1f %@", reading.decibels, reading.unit)
        case .connecting: meter = .connecting
        case .disconnected: meter = .disconnected
        case .notResponding: meter = .notResponding
        case .accessDenied: meter = .accessDenied
        case .failed: meter = .error
        }
        if meter != was { report() }
    }
}

/// Notices a sound meter being plugged in, without opening it.
@MainActor
public final class MeterWatcher: ObservableObject {
    @Published public private(set) var isPluggedIn = false
    private var provider: IOHIDDeviceProvider?

    public init() {}

    public func start() {
        guard provider == nil else { return }
        let new = IOHIDDeviceProvider()
        provider = new
        new.onDevicesChanged = { @Sendable [weak self, weak new] in
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.isPluggedIn = new?.isDevicePresent ?? false } }
        }
        new.start()
    }

    public func stop() {
        provider?.stop()
        provider = nil
        isPluggedIn = false
    }
}

/// REAPER on this Mac. It is asked to quit normally and never forced.
@MainActor
public enum Reaper {
    public enum State: String { case none, closed, open }
    private static let identifier = "com.cockos.reaper"

    private static var running: NSRunningApplication? {
        NSRunningApplication.runningApplications(withBundleIdentifier: identifier).first { !$0.isTerminated }
    }
    private static var installed: URL? { NSWorkspace.shared.urlForApplication(withBundleIdentifier: identifier) }

    public static var state: State { running != nil ? .open : installed != nil ? .closed : .none }

    /// (HTTP status, message for the touchscreen)
    static func restart() async -> (Int, String) {
        let app = running?.bundleURL ?? installed
        if let old = running {
            _ = old.terminate()
            guard await wait(18, until: { running == nil }) else {
                return (409, "REAPER did not quit. Look at the Mac: it may be asking to save.")
            }
        }
        guard let app = app else { return (502, "REAPER isn't installed on that Mac.") }
        do {
            _ = try await NSWorkspace.shared.openApplication(at: app, configuration: NSWorkspace.OpenConfiguration())
        } catch {
            return (502, "REAPER could not be opened. Check the Mac.")
        }
        guard await wait(15, until: { running != nil }) else { return (502, "REAPER did not reopen. Check the Mac.") }
        return (200, "REAPER was restarted.")
    }

    private static func wait(_ seconds: Double, until done: () -> Bool) async -> Bool {
        let end = Date().addingTimeInterval(seconds)
        while Date() < end {
            if done() { return true }
            try? await Task.sleep(nanoseconds: 300_000_000)
        }
        return done()
    }
}

/// Sends the old CM170 Meter app's recordings to the server, which keeps only
/// the ones it doesn't have. The old file is read, never changed.
enum OldRecordings {
    private static let key = "cm170RecordingsSent"
    private static var file: URL {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("CM170 Meter/recordings.sqlite")
    }

    static func send(to target: DeviceLink.Target) {
        let source = file
        guard let changed = (try? FileManager.default.attributesOfItem(atPath: source.path))?[.modificationDate] as? Date else { return }
        // Again only if the old app has recorded more, or the server is a different one.
        let mark = "\(target.server.absoluteString) \(Int(changed.timeIntervalSince1970))"
        guard UserDefaults.standard.string(forKey: key) != mark else { return }
        Task.detached(priority: .utility) {
            let copy = FileManager.default.temporaryDirectory.appendingPathComponent("cm170-\(UUID().uuidString).sqlite")
            defer { try? FileManager.default.removeItem(at: copy) }
            // A plain copy could miss the newest readings; SQLite makes a whole one.
            let tool = Process()
            tool.executableURL = URL(fileURLWithPath: "/usr/bin/sqlite3")
            tool.arguments = ["-readonly", source.path, "VACUUM INTO '\(copy.path.replacingOccurrences(of: "'", with: "''"))'"]
            tool.standardOutput = FileHandle.nullDevice
            tool.standardError = FileHandle.nullDevice
            guard (try? tool.run()) != nil else { return }
            tool.waitUntilExit()
            guard tool.terminationStatus == 0, let url = URL(string: "/api/spl/import", relativeTo: target.server) else { return }
            var request = URLRequest(url: url, timeoutInterval: 120)
            request.httpMethod = "PUT"
            for (name, value) in target.headers { request.setValue(value, forHTTPHeaderField: name) }
            guard let (_, response) = try? await URLSession.shared.upload(for: request, fromFile: copy),
                  (response as? HTTPURLResponse)?.statusCode == 200 else { return }
            UserDefaults.standard.set(mark, forKey: key)
        }
    }
}
