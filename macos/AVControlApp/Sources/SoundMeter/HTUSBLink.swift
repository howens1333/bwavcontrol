import Foundation

/// Holtek "HTUSB" framing on top of a raw HID transport. This reproduces what
/// HTUSB_WriteCmd / HTUSB_ReadData do in the Windows DLL:
///
///  * WriteCmd(n): feature report  43 01 nLo nHi 00 00 00 00, then the n bytes
///    as output reports of the form [count][<=7 bytes][0xFF padding].
///  * ReadData(n): feature report  43 04 nLo nHi 00 00 00 00, then input reports
///    of the form [count][<=7 bytes] until n bytes have been collected.
enum HTUSBFraming {
    static let controlMarker: UInt8 = 0x43   // 'C'
    static let writeOp: UInt8 = 0x01
    static let readOp: UInt8 = 0x04
    static let padByte: UInt8 = 0xFF

    static func controlReport(op: UInt8, length: Int, featureSize: Int) -> [UInt8] {
        var r = [UInt8](repeating: 0, count: max(featureSize, 4))
        r[0] = controlMarker
        r[1] = op
        r[2] = UInt8(truncatingIfNeeded: length)
        r[3] = UInt8(truncatingIfNeeded: length >> 8)
        return r
    }

    /// Splits `payload` into output reports of `reportSize` bytes.
    static func outputReports(for payload: [UInt8], reportSize: Int) -> [[UInt8]] {
        let chunk = max(reportSize - 1, 1)
        var reports: [[UInt8]] = []
        var i = 0
        while i < payload.count {
            let n = min(chunk, payload.count - i)
            var r = [UInt8](repeating: padByte, count: max(reportSize, n + 1))
            r[0] = UInt8(n)
            for k in 0..<n { r[1 + k] = payload[i + k] }
            reports.append(r)
            i += n
        }
        return reports
    }

    /// Extracts the data bytes from an input report.
    static func payload(fromInputReport r: [UInt8]) -> [UInt8] {
        guard let count = r.first else { return [] }
        let n = min(Int(count), r.count - 1)
        return n > 0 ? Array(r[1...n]) : []
    }
}

public final class HTUSBLink {
    private let transport: HIDTransport
    private let log: CM170Log?
    public var readTimeout: TimeInterval

    public init(transport: HIDTransport, readTimeout: TimeInterval = 0.4, log: CM170Log? = nil) {
        self.transport = transport
        self.readTimeout = readTimeout
        self.log = log
    }

    public func writeCommand(_ bytes: [UInt8]) throws {
        guard (1...0x100).contains(bytes.count) else { throw MeterError.invalidLength }
        let sizes = transport.reportSizes
        let header = HTUSBFraming.controlReport(op: HTUSBFraming.writeOp, length: bytes.count,
                                                featureSize: sizes.feature)
        try retrying { try self.transport.sendFeatureReport(header) }
        for report in HTUSBFraming.outputReports(for: bytes, reportSize: sizes.output) {
            try retrying { try self.transport.sendOutputReport(report) }
        }
    }

    public func flushInput() {
        transport.flushInputReports()
    }

    public func readData(count: Int) throws -> [UInt8] {
        guard (1...0x10000).contains(count) else { throw MeterError.invalidLength }
        let header = HTUSBFraming.controlReport(op: HTUSBFraming.readOp, length: count,
                                                featureSize: transport.reportSizes.feature)
        try retrying { try self.transport.sendFeatureReport(header) }

        var out: [UInt8] = []
        out.reserveCapacity(count)
        while out.count < count {
            let report = try transport.receiveInputReport(timeout: readTimeout)
            let part = HTUSBFraming.payload(fromInputReport: report)
            out.append(contentsOf: part.prefix(count - out.count))
        }
        return out
    }

    /// The Windows DLL retries failed writes (up to 1000x, busy-looping). A few quick retries are enough here.
    private func retrying(_ op: () throws -> Void) throws {
        var attempt = 0
        while true {
            do { return try op() }
            catch TransportError.ioFailure(let code) where attempt < 3 {
                attempt += 1
                log?("write failed (0x\(String(UInt32(bitPattern: code), radix: 16))), retry \(attempt)")
                Thread.sleep(forTimeInterval: 0.003)
            }
        }
    }
}
