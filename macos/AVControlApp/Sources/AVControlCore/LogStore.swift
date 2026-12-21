import Foundation
import Combine

public enum LogStream: String {
    case stdout, stderr, app
}

public enum LogLevel: Int, Comparable {
    case info = 0, warning = 1, error = 2
    public static func < (lhs: LogLevel, rhs: LogLevel) -> Bool { lhs.rawValue < rhs.rawValue }

    var tag: String {
        switch self {
        case .info: return "INFO"
        case .warning: return "WARN"
        case .error: return "ERROR"
        }
    }
}

public struct LogEntry: Identifiable {
    public let id = UUID()
    public let date: Date
    public let stream: LogStream
    public let level: LogLevel
    public let text: String

    private static let formatter: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd HH:mm:ss"
        return f
    }()

    public var timestamp: String { Self.formatter.string(from: date) }
    public var formatted: String { "\(timestamp)  \(level.tag.padding(toLength: 5, withPad: " ", startingAt: 0))  \(text)" }
}

/// Decides how serious a line of server output is. Python's http.server writes
/// its *access log* to stderr, so the stream alone says nothing about severity.
public enum LogClassifier {
    private static let statusPattern = try! NSRegularExpression(pattern: #"HTTP/\d\.\d" (\d{3})"#)
    private static let codePattern = try! NSRegularExpression(pattern: #"\bcode (\d{3}),"#)

    public static func level(for line: String) -> LogLevel {
        let range = NSRange(line.startIndex..., in: line)
        for pattern in [statusPattern, codePattern] {
            if let match = pattern.firstMatch(in: line, range: range),
               let r = Range(match.range(at: 1), in: line),
               let status = Int(line[r]) {
                if status >= 500 { return .error }
                if status >= 400 { return .warning }
                return .info
            }
        }
        let lower = line.lowercased()
        if lower.contains("traceback") || lower.contains("error") || lower.contains("exception")
            || lower.contains("fatal") || lower.contains("address already in use") {
            return .error
        }
        if lower.contains("warning") || lower.contains("deprecat") { return .warning }
        return .info
    }
}

/// Splits raw pipe data into lines. Thread safe.
final class LineBuffer {
    private let lock = NSLock()
    private var pending = Data()
    private let emit: (String) -> Void

    init(emit: @escaping (String) -> Void) { self.emit = emit }

    func append(_ data: Data) {
        var lines: [String] = []
        lock.lock()
        pending.append(data)
        while let newline = pending.firstIndex(of: 0x0A) {
            let lineData = pending.subdata(in: pending.startIndex..<newline)
            pending.removeSubrange(pending.startIndex...newline)
            lines.append(Self.decode(lineData))
        }
        lock.unlock()
        lines.forEach(emit)
    }

    func flush() {
        lock.lock()
        let rest = pending
        pending = Data()
        lock.unlock()
        if !rest.isEmpty { emit(Self.decode(rest)) }
    }

    private static func decode(_ data: Data) -> String {
        var text = String(decoding: data, as: UTF8.self)
        if text.hasSuffix("\r") { text.removeLast() }
        return text
    }
}

/// Appends log lines to ~/Library/Logs/AVControl/server.log (rotated at 5 MB).
final class LogFileWriter {
    private let queue = DispatchQueue(label: "app.bwavcontrol.logfile")
    private let url: URL
    private let limit = 5_000_000
    private var handle: FileHandle?
    private var written = 0

    init(url: URL) {
        self.url = url
        queue.sync { self.open() }
    }

    private func open() {
        let fm = FileManager.default
        try? fm.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        if let size = (try? fm.attributesOfItem(atPath: url.path))?[.size] as? NSNumber, size.intValue > limit {
            let old = url.appendingPathExtension("1")
            try? fm.removeItem(at: old)
            try? fm.moveItem(at: url, to: old)
        }
        if !fm.fileExists(atPath: url.path) {
            fm.createFile(atPath: url.path, contents: nil, attributes: [.posixPermissions: 0o600])
        }
        handle = try? FileHandle(forWritingTo: url)
        written = Int((try? handle?.seekToEnd()) ?? 0)
    }

    func write(_ entry: LogEntry) {
        queue.async {
            let data = Data((entry.formatted + "\n").utf8)
            try? self.handle?.write(contentsOf: data)
            self.written += data.count
            if self.written > self.limit {
                try? self.handle?.close()
                self.handle = nil
                self.open()
            }
        }
    }
}

/// In-memory log for the Logs window (last 5,000 lines) plus the on-disk file.
/// `append` may be called from any thread.
public final class LogStore: ObservableObject {
    @Published public private(set) var entries: [LogEntry] = []
    public static let maxEntries = 5_000

    private let lock = NSLock()
    private var inTraceback = false
    private var secrets: [String] = []
    private var fileWriter: LogFileWriter?

    public init() {}

    /// Values that must never appear in logs (Planning Center credentials).
    public func setRedactions(_ values: [String]) {
        lock.lock()
        secrets = values.filter { $0.count >= 4 }
        lock.unlock()
    }

    public func enableFileLogging(at url: URL = AppPaths.logFile) {
        fileWriter = LogFileWriter(url: url)
    }

    public func append(line raw: String, stream: LogStream) {
        lock.lock()
        var level = LogClassifier.level(for: raw)
        if raw.contains("Traceback (most recent call last)") {
            inTraceback = true
            level = .error
        } else if inTraceback {
            level = .error
            if !(raw.hasPrefix(" ") || raw.hasPrefix("\t")) { inTraceback = false }
        }
        let hidden = secrets
        lock.unlock()

        var text = raw
        for secret in hidden { text = text.replacingOccurrences(of: secret, with: "••••") }
        emit(LogEntry(date: Date(), stream: stream, level: level, text: text))
    }

    public func appendApp(_ text: String, level: LogLevel = .info) {
        emit(LogEntry(date: Date(), stream: .app, level: level, text: text))
    }

    private func emit(_ entry: LogEntry) {
        fileWriter?.write(entry)
        DispatchQueue.main.async { [weak self] in
            guard let self = self else { return }
            self.entries.append(entry)
            let overflow = self.entries.count - Self.maxEntries
            if overflow > 0 { self.entries.removeFirst(overflow) }
        }
    }

    /// Most recent error line at or after `date` (used to explain a failed start).
    public func lastError(since date: Date) -> String? {
        entries.last(where: { $0.level == .error && $0.stream != .app && $0.date >= date })?.text
    }

    public func clear() {
        DispatchQueue.main.async { [weak self] in self?.entries.removeAll() }
    }

    public func plainText(errorsOnly: Bool = false) -> String {
        entries.filter { !errorsOnly || $0.level >= .warning }.map(\.formatted).joined(separator: "\n")
    }
}
