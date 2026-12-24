import Foundation
import Combine
import Darwin

public enum ServerState: Equatable {
    case stopped
    case starting
    case running
    case stopping
    case failed(String)

    public var title: String {
        switch self {
        case .stopped: return "Stopped"
        case .starting: return "Starting…"
        case .running: return "Running"
        case .stopping: return "Stopping…"
        case .failed: return "Error"
        }
    }

    public var isTransitioning: Bool { self == .starting || self == .stopping }
}

/// Owns the AVControl Python server as a child process.
///
/// No SwiftUI in here. The UI observes `state`, `startedAt` and the log store.
///
/// Guarantees:
///  * at most one server process (operations are serialised; the port is
///    checked before launch; a leftover server from a crashed app is reaped)
///  * `.running` only after the port accepts connections *and* the listener is
///    our child process
///  * unexpected exits and unresponsive servers become `.failed`, never `.running`
///  * in the Kids Room, a server that ran and then died is started again
///  * stop = SIGTERM, then SIGKILL after 5 s
@MainActor
public final class ServerProcessManager: ObservableObject {

    @Published public private(set) var state: ServerState = .stopped
    @Published public private(set) var startedAt: Date?
    @Published public private(set) var processID: Int32?
    /// Set when the last failure is fixed by opening Configuration.
    @Published public private(set) var failureNeedsConfiguration = false

    public let logStore: LogStore
    private let makeConfiguration: () throws -> ServerLaunchConfiguration

    private var process: Process?
    private var expectedExit = false
    private var pendingFailure: String?
    private var runStartedAt = Date()
    private var healthTask: Task<Void, Never>?
    private var operationInFlight = false

    private let startupTimeout: TimeInterval = 20
    private let stopTimeout: TimeInterval = 5

    public init(logStore: LogStore, configuration: @escaping () throws -> ServerLaunchConfiguration) {
        self.logStore = logStore
        self.makeConfiguration = configuration
    }

    public var hasLiveProcess: Bool { process?.isRunning ?? false }

    // MARK: - Public operations

    public func start() async {
        guard !operationInFlight else { return }
        operationInFlight = true
        defer { operationInFlight = false }
        await performStart()
    }

    public func stop() async {
        guard !operationInFlight else { return }
        operationInFlight = true
        defer { operationInFlight = false }
        await performStop()
    }

    public func restart() async {
        guard !operationInFlight else { return }
        operationInFlight = true
        defer { operationInFlight = false }
        logStore.appendApp("Restarting server…")
        await performStop()
        await performStart()
    }

    /// Used when the app quits. Unlike `stop()` this is not blocked by an
    /// in-flight start/stop, so quitting mid-startup can't orphan the server.
    public func shutdown() async {
        guard let child = process, child.isRunning else { return }
        let pid = child.processIdentifier
        expectedExit = true
        healthTask?.cancel()
        child.terminate()
        if await waitForExit(pid: pid, timeout: stopTimeout) { return }
        kill(pid, SIGKILL)
        _ = await waitForExit(pid: pid, timeout: 2)
    }

    /// Last-resort synchronous kill, used while the app is terminating.
    public func forceKillIfRunning() {
        if let process = process, process.isRunning {
            kill(process.processIdentifier, SIGKILL)
        }
        try? FileManager.default.removeItem(at: AppPaths.pidFile)
    }

    // MARK: - Start

    private func performStart() async {
        switch state {
        case .running, .starting, .stopping: return
        case .stopped, .failed: break
        }

        state = .starting
        startedAt = nil
        failureNeedsConfiguration = false
        pendingFailure = nil
        runStartedAt = Date()

        let config: ServerLaunchConfiguration
        do {
            config = try makeConfiguration()
        } catch {
            fail(error.localizedDescription, needsConfiguration: (error as? ServerError)?.needsConfiguration ?? false)
            return
        }
        logStore.setRedactions(config.secrets)

        await reapLeftoverServer(scriptName: config.runtime.serverScript.lastPathComponent)

        if PortProbe.isListening(port: config.port) {
            let owners = await PortProbe.listeningProcessIDs(port: config.port)
            let who = owners.isEmpty ? "" : " (process \(owners.map(String.init).joined(separator: ", ")))"
            fail("Port \(config.port) is already in use\(who). If Control Server is running from Terminal, stop it there first.")
            return
        }

        do {
            try FileManager.default.createDirectory(at: config.dataDirectory, withIntermediateDirectories: true)
        } catch {
            fail("Could not create the data folder: \(error.localizedDescription)")
            return
        }

        let child = Process()
        child.executableURL = config.runtime.python
        child.arguments = ["-u", config.runtime.serverScript.path]
        child.currentDirectoryURL = config.dataDirectory
        child.environment = config.environment
        child.standardInput = FileHandle.nullDevice

        let out = Pipe()
        let err = Pipe()
        child.standardOutput = out
        child.standardError = err
        Self.installReader(on: out, stream: .stdout, store: logStore)
        Self.installReader(on: err, stream: .stderr, store: logStore)

        expectedExit = false
        child.terminationHandler = Self.makeTerminationHandler(for: self)

        logStore.appendApp("Starting Control Server \(AppInfo.version)…")
        do {
            try child.run()
        } catch {
            fail("Could not launch the server: \(error.localizedDescription)")
            return
        }
        process = child
        processID = child.processIdentifier
        try? "\(child.processIdentifier)\n".write(to: AppPaths.pidFile, atomically: true, encoding: .utf8)

        // Wait until the server really accepts connections.
        let deadline = Date().addingTimeInterval(startupTimeout)
        while Date() < deadline, state == .starting {
            if !child.isRunning { break }
            if PortProbe.isListening(port: config.port), child.isRunning {
                let owners = await PortProbe.listeningProcessIDs(port: config.port)
                if owners.isEmpty || owners.contains(child.processIdentifier) {
                    if state == .starting && child.isRunning {
                        markRunning(pid: child.processIdentifier, port: config.port)
                    }
                } else {
                    // Something else owns the port; our child is about to die.
                    pendingFailure = "Port \(config.port) is in use by another process."
                    child.terminate()
                }
                break
            }
            try? await Task.sleep(nanoseconds: 250_000_000)
        }

        if state == .starting {
            if child.isRunning {
                pendingFailure = "The server did not start listening within \(Int(startupTimeout)) seconds."
                expectedExit = false
                child.terminate()
            }
            // Give the exit handler a moment to report why it exited.
            for _ in 0..<20 where state == .starting {
                try? await Task.sleep(nanoseconds: 100_000_000)
            }
            if state == .starting { fail("The server did not start.") }
        }
    }

    private func markRunning(pid: Int32, port: Int) {
        state = .running
        startedAt = Date()
        logStore.appendApp("Server is running on port \(port) (pid \(pid)).")
        startHealthMonitor(pid: pid, port: port)
    }

    // MARK: - Stop

    private func performStop() async {
        guard let child = process, child.isRunning else {
            if case .failed = state { state = .stopped }
            return
        }
        let pid = child.processIdentifier
        state = .stopping
        expectedExit = true
        healthTask?.cancel()
        logStore.appendApp("Stopping server (pid \(pid))…")
        child.terminate() // SIGTERM

        if await waitForExit(pid: pid, timeout: stopTimeout) { return }
        logStore.appendApp("Server did not stop within \(Int(stopTimeout)) seconds; forcing it to quit.", level: .warning)
        kill(pid, SIGKILL)
        _ = await waitForExit(pid: pid, timeout: 2)
    }

    private func waitForExit(pid: Int32, timeout: TimeInterval) async -> Bool {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if process == nil || process?.processIdentifier != pid { return true }
            try? await Task.sleep(nanoseconds: 50_000_000)
        }
        return process == nil || process?.processIdentifier != pid
    }

    // MARK: - Exit handling

    private func handleExit(pid: Int32, status: Int32, reason: Process.TerminationReason) {
        guard process?.processIdentifier == pid else { return }
        let ranFine = startedAt.map { Date().timeIntervalSince($0) > 10 } ?? false
        healthTask?.cancel()
        healthTask = nil
        process = nil
        processID = nil
        startedAt = nil
        try? FileManager.default.removeItem(at: AppPaths.pidFile)

        if expectedExit {
            logStore.appendApp("Server stopped.")
            state = .stopped
            return
        }

        let how = reason == .uncaughtSignal ? "was killed by signal \(status)" : "exited with code \(status)"
        logStore.appendApp("Server \(how).", level: .error)
        let base = pendingFailure ?? "The server \(how) unexpectedly."
        pendingFailure = nil
        state = .failed(base)

        // Nobody is upstairs to press Start, so the Kids Room's server comes back
        // by itself. One that dies right after starting stays stopped, to be seen.
        if ranFine, Room.current() == .kids {
            logStore.appendApp("Starting the server again in 3 seconds…")
            Task { @MainActor [weak self] in
                try? await Task.sleep(nanoseconds: 3_000_000_000)
                guard let self = self, case .failed = self.state else { return }
                await self.start()
            }
        }

        // Pipe output arrives slightly after the exit callback; add the
        // server's own last error line to the message once it has.
        let runStart = runStartedAt
        Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: 300_000_000)
            guard let self = self, self.state == .failed(base),
                  let detail = self.logStore.lastError(since: runStart) else { return }
            self.state = .failed("\(base) \(detail)")
        }
    }

    private func fail(_ message: String, needsConfiguration: Bool = false) {
        logStore.appendApp(message, level: .error)
        failureNeedsConfiguration = needsConfiguration
        state = .failed(message)
        startedAt = nil
    }

    // MARK: - Health

    private func startHealthMonitor(pid: Int32, port: Int) {
        healthTask?.cancel()
        healthTask = Task { [weak self] in
            var misses = 0
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 5_000_000_000)
                guard let self = self, !Task.isCancelled,
                      self.state == .running, self.processID == pid else { return }
                if PortProbe.isListening(port: port) {
                    misses = 0
                } else {
                    misses += 1
                    if misses >= 3 {
                        self.pendingFailure = "The server stopped responding on port \(port) and was shut down."
                        self.expectedExit = false
                        self.process?.terminate()
                        return
                    }
                }
            }
        }
    }

    // MARK: - Output

    // These run on background threads, so they are built in nonisolated
    // functions and don't inherit the main actor.
    nonisolated private static func makeTerminationHandler(for manager: ServerProcessManager) -> (Process) -> Void {
        return { [weak manager] finished in
            let pid = finished.processIdentifier
            let status = finished.terminationStatus
            let reason = finished.terminationReason
            Task { @MainActor in
                manager?.handleExit(pid: pid, status: status, reason: reason)
            }
        }
    }

    nonisolated private static func installReader(on pipe: Pipe, stream: LogStream, store: LogStore) {
        let buffer = LineBuffer { line in store.append(line: line, stream: stream) }
        pipe.fileHandleForReading.readabilityHandler = { handle in
            let data = handle.availableData
            if data.isEmpty {            // EOF: the child closed its end
                buffer.flush()
                handle.readabilityHandler = nil
            } else {
                buffer.append(data)
            }
        }
    }

    // MARK: - Leftovers from a crashed app

    /// If a previous AVControl crashed or was force-quit, its server may still
    /// be running. The PID file tells us; `ps` confirms the PID still belongs
    /// to our server (PIDs get reused) before we stop it.
    private func reapLeftoverServer(scriptName: String) async {
        guard let text = try? String(contentsOf: AppPaths.pidFile, encoding: .utf8),
              let pid = Int32(text.trimmingCharacters(in: .whitespacesAndNewlines)), pid > 1 else { return }
        defer { try? FileManager.default.removeItem(at: AppPaths.pidFile) }

        guard kill(pid, 0) == 0 else { return }
        let command = await SystemTool.commandLine(pid: pid) ?? ""
        guard command.contains("python"), command.contains(scriptName) else { return }

        logStore.appendApp("Found a leftover server (pid \(pid)) from an earlier session; stopping it.", level: .warning)
        kill(pid, SIGTERM)
        for _ in 0..<30 {
            if kill(pid, 0) != 0 { return }
            try? await Task.sleep(nanoseconds: 100_000_000)
        }
        kill(pid, SIGKILL)
        try? await Task.sleep(nanoseconds: 300_000_000)
    }
}
