import Foundation

/// Payload sizes of the device's HID reports, in bytes, EXCLUDING any report ID byte.
/// (The Windows code derives chunking from HIDP_CAPS lengths minus one; same thing.)
public struct HIDReportSizes: Equatable {
    public var input: Int
    public var output: Int
    public var feature: Int
    public init(input: Int, output: Int, feature: Int) {
        self.input = input; self.output = output; self.feature = feature
    }
    /// The CM170's Holtek firmware uses 8-byte reports (derived from the DLL's chunking).
    public static let holtekDefault = HIDReportSizes(input: 8, output: 8, feature: 8)
}

/// One open HID interface. All reports use report ID 0 (the device has no report IDs).
/// Implemented by the IOKit transport on macOS and by a fake device in tests.
public protocol HIDTransport: AnyObject {
    var reportSizes: HIDReportSizes { get }
    /// Windows: HidD_SetFeature.
    func sendFeatureReport(_ bytes: [UInt8]) throws
    /// Windows: WriteFile on the HID handle.
    func sendOutputReport(_ bytes: [UInt8]) throws
    /// Windows: HidD_FlushQueue. Drops input reports received but not yet read.
    func flushInputReports()
    /// Blocks up to `timeout` for the next input report (payload only, no report ID).
    func receiveInputReport(timeout: TimeInterval) throws -> [UInt8]
    func close()
}

/// Finds CM170s and opens them. Hotplug is reported through `onDevicesChanged`.
public protocol HIDDeviceProvider: AnyObject {
    /// Called (on any thread) when a matching device arrives or departs.
    var onDevicesChanged: (() -> Void)? { get set }
    var isDevicePresent: Bool { get }
    func start()
    func stop()
    func openDevice() throws -> HIDTransport
}
