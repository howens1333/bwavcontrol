import Foundation

/// A pretend CM170 for development: lets the whole app (menu bar, recording, local server, ProPresenter
/// layout) be exercised with no meter attached. It speaks the real Holtek protocol through the real
/// code path, replacing only the USB hardware. Enabled only by `--simulate` / CM170_SIMULATE=1,
/// and everything it produces is flagged `"simulated": true` in the API.
public final class SimulatedMeterTransport: HIDTransport {
    public let reportSizes = HIDReportSizes.holtekDefault
    private let level: () -> Int
    private let cond = NSCondition()
    private var expectedCommand = 0
    private var commandBytes: [UInt8] = []
    private var pendingResponse: [UInt8] = []
    private var inputQueue: [[UInt8]] = []

    public init(levelTenths: @escaping () -> Int) { self.level = levelTenths }

    public func sendFeatureReport(_ bytes: [UInt8]) throws {
        cond.lock(); defer { cond.unlock() }
        guard bytes.count >= 4, bytes[0] == 0x43 else { return }
        let length = Int(bytes[2]) | Int(bytes[3]) << 8
        if bytes[1] == 0x01 { expectedCommand = length; commandBytes = [] }
        if bytes[1] == 0x04 {
            let data = Array(pendingResponse.prefix(length)); pendingResponse = []
            var i = 0
            while i < data.count {
                let n = min(7, data.count - i)
                var r = [UInt8](repeating: 0xFF, count: 8); r[0] = UInt8(n)
                for k in 0..<n { r[1 + k] = data[i + k] }
                inputQueue.append(r); i += n
            }
            cond.broadcast()
        }
    }

    public func sendOutputReport(_ bytes: [UInt8]) throws {
        cond.lock(); defer { cond.unlock() }
        let n = Int(bytes[0])
        commandBytes.append(contentsOf: bytes[1...n])
        guard commandBytes.count >= expectedCommand, expectedCommand == 7, commandBytes[1] == 0x41 else { return }
        var f = [UInt8](repeating: 0, count: 32)
        let tenths = level()
        f[0] = 2; f[31] = 3; f[1] = 0x08 | 0x10          // dBA, FAST
        f[5] = UInt8(tenths >> 8); f[6] = UInt8(tenths & 0xFF)
        f[0x1E] = commandBytes[5]
        pendingResponse = f
    }

    public func flushInputReports() { cond.lock(); inputQueue.removeAll(); cond.unlock() }

    public func receiveInputReport(timeout: TimeInterval) throws -> [UInt8] {
        cond.lock(); defer { cond.unlock() }
        let deadline = Date().addingTimeInterval(timeout)
        while inputQueue.isEmpty { if !cond.wait(until: deadline) { throw TransportError.timeout } }
        return inputQueue.removeFirst()
    }

    public func close() {}
}

public final class SimulatedMeterProvider: HIDDeviceProvider {
    public var onDevicesChanged: (() -> Void)?
    public var isDevicePresent: Bool { true }
    private let launchedAt = Date()
    private let countLock = NSLock()
    private var opened = 0
    /// How many times the device was opened (the app must only ever open one pipeline).
    public var openCount: Int { countLock.lock(); defer { countLock.unlock() }; return opened }
    public init() {}
    public func start() { onDevicesChanged?() }
    public func stop() {}

    public func openDevice() throws -> HIDTransport {
        countLock.lock(); opened += 1; countLock.unlock()
        let t0 = launchedAt
        return SimulatedMeterTransport(levelTenths: {
            // Gentle 55-85 dB swell with a little ripple, so a display visibly moves.
            let t = Date().timeIntervalSince(t0)
            let db = 70 + 12 * sin(t / 4) + 3 * sin(t * 2.3)
            return Int((db * 10).rounded())
        })
    }
}
