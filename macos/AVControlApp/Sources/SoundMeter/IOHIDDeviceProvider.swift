#if os(macOS)
import Foundation
import IOKit
import IOKit.hid

/// Watches for CM170s (VID 0x04D9 / PID 0xE000) with IOHIDManager and opens them.
///
/// IOKit callbacks are scheduled on the MAIN run loop, so the main run loop must be
/// running (it is in the menu bar app; the --probe mode runs it explicitly).
public final class IOHIDDeviceProvider: HIDDeviceProvider {
    public var onDevicesChanged: (() -> Void)?

    private let log: CM170Log?
    private let lock = NSLock()
    private var devices: [IOHIDDevice] = []
    private var manager: IOHIDManager?

    public init(log: CM170Log? = nil) { self.log = log }

    public var isDevicePresent: Bool {
        lock.lock(); defer { lock.unlock() }
        return !devices.isEmpty
    }

    public func start() {
        guard manager == nil else { return }
        let mgr = IOHIDManagerCreate(kCFAllocatorDefault, IOOptionBits(kIOHIDOptionsTypeNone))
        let matching: [String: Any] = [
            kIOHIDVendorIDKey: Int(CM170.vendorID),
            kIOHIDProductIDKey: Int(CM170.productID),
        ]
        IOHIDManagerSetDeviceMatching(mgr, matching as CFDictionary)

        let context = Unmanaged.passUnretained(self).toOpaque()
        IOHIDManagerRegisterDeviceMatchingCallback(mgr, { context, _, _, device in
            guard let context = context else { return }
            Unmanaged<IOHIDDeviceProvider>.fromOpaque(context).takeUnretainedValue().deviceArrived(device)
        }, context)
        IOHIDManagerRegisterDeviceRemovalCallback(mgr, { context, _, _, device in
            guard let context = context else { return }
            Unmanaged<IOHIDDeviceProvider>.fromOpaque(context).takeUnretainedValue().deviceRemoved(device)
        }, context)

        IOHIDManagerScheduleWithRunLoop(mgr, CFRunLoopGetMain(), CFRunLoopMode.commonModes.rawValue)
        let result = IOHIDManagerOpen(mgr, IOOptionBits(kIOHIDOptionsTypeNone))
        if result != kIOReturnSuccess {
            // Not fatal: matching callbacks still fire; the per-device open reports real errors.
            log?("IOHIDManagerOpen returned 0x\(String(UInt32(bitPattern: result), radix: 16))")
        }
        manager = mgr
    }

    public func stop() {
        guard let mgr = manager else { return }
        IOHIDManagerRegisterDeviceMatchingCallback(mgr, nil, nil)
        IOHIDManagerRegisterDeviceRemovalCallback(mgr, nil, nil)
        IOHIDManagerUnscheduleFromRunLoop(mgr, CFRunLoopGetMain(), CFRunLoopMode.commonModes.rawValue)
        _ = IOHIDManagerClose(mgr, IOOptionBits(kIOHIDOptionsTypeNone))
        manager = nil
        lock.lock(); devices.removeAll(); lock.unlock()
    }

    public func openDevice() throws -> HIDTransport {
        lock.lock()
        // A device can expose several HID interfaces with the same VID/PID. The Windows
        // DLL takes the first match; we prefer one that supports input, output and feature reports.
        let candidates = devices.sorted { score($0) > score($1) }
        lock.unlock()

        guard !candidates.isEmpty else { throw TransportError.noDevice }
        var lastError: Error = TransportError.noDevice
        for device in candidates {
            do { return try IOHIDDeviceTransport(device: device, log: log) }
            catch { lastError = error }
        }
        throw lastError
    }

    private func score(_ device: IOHIDDevice) -> Int {
        [kIOHIDMaxInputReportSizeKey, kIOHIDMaxOutputReportSizeKey, kIOHIDMaxFeatureReportSizeKey]
            .filter { hidIntProperty(device, $0) > 0 }.count
    }

    private func deviceArrived(_ device: IOHIDDevice) {
        lock.lock()
        if !devices.contains(where: { CFEqual($0, device) }) { devices.append(device) }
        lock.unlock()
        log?("CM170 interface arrived")
        onDevicesChanged?()
    }

    private func deviceRemoved(_ device: IOHIDDevice) {
        lock.lock()
        devices.removeAll { CFEqual($0, device) }
        lock.unlock()
        log?("CM170 interface removed")
        onDevicesChanged?()
    }
}
#endif
