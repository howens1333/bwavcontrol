#if os(macOS)
import Foundation
import IOKit
import IOKit.hid

// IOReturn codes written out numerically: the IOKit error macros are function-like
// and are not reliably imported into Swift.
private enum IOCode {
    static let noDevice: UInt32 = 0xE00002C0
    static let exclusiveAccess: UInt32 = 0xE00002C5
    static let notPermitted: UInt32 = 0xE00002E2
}

private func mapError(_ r: IOReturn, whileOpening: Bool) -> TransportError {
    switch UInt32(bitPattern: r) {
    case IOCode.noDevice: return .disconnected
    case IOCode.notPermitted: return .accessDenied
    default: return whileOpening ? .openFailed(code: r) : .ioFailure(code: r)
    }
}

func hidIntProperty(_ device: IOHIDDevice, _ key: String) -> Int {
    (IOHIDDeviceGetProperty(device, key as CFString) as? NSNumber)?.intValue ?? 0
}

/// Input reports are delivered on the main run loop (see IOHIDDeviceProvider); this
/// box just queues them for the polling thread. It is retained once on behalf of
/// IOKit's callbacks and released on the main thread after the device is unscheduled,
/// so an in-flight callback can never touch freed memory.
final class ReportBox {
    let buffer: UnsafeMutablePointer<UInt8>
    let capacity: Int
    private let cond = NSCondition()
    private var queue: [[UInt8]] = []
    private var removed = false
    private var closed = false

    init(capacity: Int) {
        self.capacity = capacity
        buffer = UnsafeMutablePointer<UInt8>.allocate(capacity: capacity)
        buffer.initialize(repeating: 0, count: capacity)
    }
    deinit { buffer.deallocate() }

    func push(_ bytes: [UInt8]) {
        cond.lock()
        if !closed {
            if queue.count >= 256 { queue.removeFirst() }
            queue.append(bytes)
            cond.broadcast()
        }
        cond.unlock()
    }
    func markRemoved() { cond.lock(); removed = true; cond.broadcast(); cond.unlock() }
    func markClosed() { cond.lock(); closed = true; queue.removeAll(); cond.broadcast(); cond.unlock() }
    func flush() { cond.lock(); queue.removeAll(); cond.unlock() }

    func next(timeout: TimeInterval) throws -> [UInt8] {
        cond.lock(); defer { cond.unlock() }
        let deadline = Date().addingTimeInterval(timeout)
        while queue.isEmpty {
            if removed || closed { throw TransportError.disconnected }
            if !cond.wait(until: deadline) { throw TransportError.timeout }
        }
        return queue.removeFirst()
    }
}

final class IOHIDDeviceTransport: HIDTransport {
    let reportSizes: HIDReportSizes
    private let device: IOHIDDevice
    private let box: ReportBox
    private let boxPointer: UnsafeMutableRawPointer
    private let lock = NSLock()
    private var isClosed = false
    private let log: CM170Log?

    init(device: IOHIDDevice, log: CM170Log?) throws {
        self.device = device
        self.log = log

        let open = IOHIDDeviceOpen(device, IOOptionBits(kIOHIDOptionsTypeNone))
        guard open == kIOReturnSuccess else {
            log?("IOHIDDeviceOpen failed: 0x\(String(UInt32(bitPattern: open), radix: 16))")
            throw mapError(open, whileOpening: true)
        }

        func size(_ v: Int) -> Int { v > 0 ? v : HIDReportSizes.holtekDefault.input }
        reportSizes = HIDReportSizes(
            input: size(hidIntProperty(device, kIOHIDMaxInputReportSizeKey)),
            output: size(hidIntProperty(device, kIOHIDMaxOutputReportSizeKey)),
            feature: size(hidIntProperty(device, kIOHIDMaxFeatureReportSizeKey)))

        box = ReportBox(capacity: max(reportSizes.input, 8) + 8)
        boxPointer = Unmanaged.passRetained(box).toOpaque()

        IOHIDDeviceRegisterInputReportCallback(
            device, box.buffer, box.capacity,
            { context, _, _, _, _, report, length in
                guard let context = context, length > 0 else { return }
                let box = Unmanaged<ReportBox>.fromOpaque(context).takeUnretainedValue()
                box.push(Array(UnsafeBufferPointer(start: report, count: length)))
            }, boxPointer)

        IOHIDDeviceRegisterRemovalCallback(
            device,
            { context, _, _ in
                guard let context = context else { return }
                Unmanaged<ReportBox>.fromOpaque(context).takeUnretainedValue().markRemoved()
            }, boxPointer)

        IOHIDDeviceScheduleWithRunLoop(device, CFRunLoopGetMain(), CFRunLoopMode.commonModes.rawValue)
    }

    func sendFeatureReport(_ bytes: [UInt8]) throws {
        try setReport(kIOHIDReportTypeFeature, bytes)
    }

    func sendOutputReport(_ bytes: [UInt8]) throws {
        try setReport(kIOHIDReportTypeOutput, bytes)
    }

    private func setReport(_ type: IOHIDReportType, _ bytes: [UInt8]) throws {
        lock.lock(); let closed = isClosed; lock.unlock()
        if closed { throw TransportError.disconnected }
        // Report ID 0: the device has no numbered reports, so no ID byte is included.
        let result = bytes.withUnsafeBufferPointer {
            IOHIDDeviceSetReport(device, type, 0, $0.baseAddress!, bytes.count)
        }
        if result != kIOReturnSuccess {
            log?("IOHIDDeviceSetReport failed: 0x\(String(UInt32(bitPattern: result), radix: 16))")
            throw mapError(result, whileOpening: false)
        }
    }

    func flushInputReports() { box.flush() }

    func receiveInputReport(timeout: TimeInterval) throws -> [UInt8] {
        try box.next(timeout: timeout)
    }

    func close() {
        lock.lock()
        if isClosed { lock.unlock(); return }
        isClosed = true
        lock.unlock()

        IOHIDDeviceRegisterInputReportCallback(device, box.buffer, box.capacity, nil, nil)
        IOHIDDeviceRegisterRemovalCallback(device, nil, nil)
        IOHIDDeviceUnscheduleFromRunLoop(device, CFRunLoopGetMain(), CFRunLoopMode.commonModes.rawValue)
        _ = IOHIDDeviceClose(device, IOOptionBits(kIOHIDOptionsTypeNone))
        box.markClosed()

        // Release on the thread that runs the callbacks, after any in-flight one has finished.
        let pointer = boxPointer
        DispatchQueue.main.async { Unmanaged<ReportBox>.fromOpaque(pointer).release() }
    }
}
#endif
