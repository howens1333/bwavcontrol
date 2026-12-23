import Foundation

/// A decoded response to the 'A' (poll) command.
///
/// Frame layout (32 bytes), from SE323.exe's real-time poller and Control Panel code:
///   [0]      0x02 (STX)
///   [1]      flags: 0x01 REC, 0x04 MAX/MIN mode, 0x08 A-weighting (clear = C),
///            0x10 FAST (clear = SLOW), 0x40 under-range, 0x80 over-range
///   [2]      flags: 0x10 memory full
///   [5..6]   instantaneous level, big-endian, in tenths of a dB
///   [0x1E]   echo of the sequence number sent in the command
///   [0x1F]   0x03 (ETX)
public struct MeterReading: Equatable {
    public enum FrequencyWeighting: String, Equatable { case a = "A", c = "C" }
    public enum TimeWeighting: String, Equatable { case fast = "FAST", slow = "SLOW" }

    public let decibels: Double
    public let frequencyWeighting: FrequencyWeighting
    public let timeWeighting: TimeWeighting
    public let isOverRange: Bool
    public let isUnderRange: Bool
    public let isMaxMinMode: Bool
    public let isRecording: Bool
    public let isMemoryFull: Bool
    public let sequenceEcho: UInt8
    public let rawFrame: [UInt8]

    public var unit: String { "dB" + frequencyWeighting.rawValue }

    public init(frame: [UInt8]) throws {
        guard frame.count == CM170.responseLength else {
            throw MeterError.invalidFrame("expected \(CM170.responseLength) bytes, got \(frame.count)")
        }
        guard frame[0] == CM170.stx, frame[CM170.responseLength - 1] == CM170.etx else {
            throw MeterError.invalidFrame("missing STX/ETX framing")
        }
        let raw = (Int(frame[5]) << 8) | Int(frame[6])
        decibels = Double(raw) / 10.0
        let f1 = frame[1]
        frequencyWeighting = (f1 & 0x08) != 0 ? .a : .c
        timeWeighting = (f1 & 0x10) != 0 ? .fast : .slow
        isOverRange = (f1 & 0x80) != 0
        isUnderRange = (f1 & 0x40) != 0
        isMaxMinMode = (f1 & 0x04) != 0
        isRecording = (f1 & 0x01) != 0
        isMemoryFull = (frame[2] & 0x10) != 0
        sequenceEcho = frame[0x1E]
        rawFrame = frame
    }
}
