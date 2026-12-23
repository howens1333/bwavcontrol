import Foundation

/// A live conversation with one open meter.
public final class MeterSession {
    private let transport: HIDTransport
    private let link: HTUSBLink
    private let log: CM170Log?
    private var sequence: UInt8 = 0

    public init(transport: HIDTransport, readTimeout: TimeInterval = 0.4, log: CM170Log? = nil) {
        self.transport = transport
        self.link = HTUSBLink(transport: transport, readTimeout: readTimeout, log: log)
        self.log = log
    }

    /// One full exchange, exactly as the Windows real-time poller does it:
    /// WriteCmd(poll) -> FlushQueue -> ReadData(32).
    public func readMeasurement() throws -> MeterReading {
        sequence &+= 1
        try link.writeCommand(MeterCommand.poll(sequence: sequence).bytes)
        link.flushInput()
        let frame = try link.readData(count: CM170.responseLength)
        let reading = try MeterReading(frame: frame)
        if reading.sequenceEcho != sequence {
            // The Windows app treats this as non-fatal too, so we only note it.
            log?("sequence echo \(reading.sequenceEcho) != sent \(sequence)")
        }
        return reading
    }

    /// Sends 'K' and returns the raw 32-byte reply (diagnostics only).
    public func identify() throws -> [UInt8] {
        try link.writeCommand(MeterCommand.identify.bytes)
        link.flushInput()
        return try link.readData(count: CM170.responseLength)
    }

    public var reportSizes: HIDReportSizes { transport.reportSizes }

    public func close() { transport.close() }
}
