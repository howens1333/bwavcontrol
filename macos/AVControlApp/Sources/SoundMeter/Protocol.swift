import Foundation

/// Optional logging hook. The core never prints on its own.
public typealias CM170Log = (String) -> Void

/// Constants for the Galaxy Audio CM170 (Center 323 family) USB protocol.
/// Everything here was derived from static analysis of the Windows software
/// (SE323.exe + Holtek HTUSB.dll). See PROTOCOL.md for the evidence.
public enum CM170 {
    /// Holtek Semiconductor.
    public static let vendorID: UInt16 = 0x04D9
    public static let productID: UInt16 = 0xE000

    /// A command frame is always 7 bytes: STX, command, 4 argument bytes, ETX.
    public static let commandLength = 7
    /// Every reply to a command is 32 bytes: STX ... ETX.
    public static let responseLength = 32

    public static let stx: UInt8 = 0x02
    public static let etx: UInt8 = 0x03
}

/// The only commands this app ever sends. Deliberately NOT included:
/// the memory-erase command and the unexplained `Q` (0x51) command.
public enum MeterCommand: Equatable {
    /// 'A' (0x41): returns the live reading. Byte 5 carries a rolling sequence
    /// number that the meter echoes back in response byte 0x1E.
    case poll(sequence: UInt8)
    /// 'K' (0x4B): identification (response bytes 0x17...0x19 are "323" on the SE323).
    case identify

    public var bytes: [UInt8] {
        switch self {
        case .poll(let seq):
            return [CM170.stx, 0x41, 0, 0, 0, seq, CM170.etx]
        case .identify:
            return [CM170.stx, 0x4B, 0, 0, 0, 0, CM170.etx]
        }
    }
}

public enum TransportError: Error, Equatable {
    case timeout
    case disconnected
    case accessDenied
    case noDevice
    case ioFailure(code: Int32)
    case openFailed(code: Int32)
}

extension TransportError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .timeout: return "Timed out waiting for the meter"
        case .disconnected: return "The meter was disconnected"
        case .accessDenied: return "macOS denied access to the USB device"
        case .noDevice: return "No CM170 found"
        case .ioFailure(let c): return "USB I/O error (0x\(String(UInt32(bitPattern: c), radix: 16)))"
        case .openFailed(let c): return "Could not open the meter (0x\(String(UInt32(bitPattern: c), radix: 16)))"
        }
    }
}

public enum MeterError: Error, Equatable {
    case invalidFrame(String)
    case invalidLength
}
