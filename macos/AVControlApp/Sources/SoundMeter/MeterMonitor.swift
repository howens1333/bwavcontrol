import Foundation

public enum MeterState: Equatable {
    /// No CM170 is attached.
    case disconnected
    /// A CM170 is attached and is being opened.
    case connecting
    /// Receiving readings.
    case live(MeterReading)
    /// Attached, but it stopped answering (e.g. powered off). Retrying.
    case notResponding
    /// macOS refused access to the device (Input Monitoring / permissions).
    case accessDenied
    /// Attached but could not be opened for another reason.
    case failed(String)
}

/// Owns the poll loop: finds the meter, opens it, polls ~4x/s, and recovers from
/// unplug / replug / power-off. All work happens on one private serial queue;
/// `onStateChange` is called on that queue, only when the state actually changes.
public final class MeterMonitor {
    public struct Timing {
        public var pollInterval: TimeInterval = 0.25
        public var idleInterval: TimeInterval = 1.0      // nothing attached (hotplug also wakes us)
        public var retryInterval: TimeInterval = 1.5     // after an open failure
        /// Waits after a meter that is plugged in doesn't answer, longer each time. A CM170 whose USB is
        /// stuck refuses everything, and asking nonstop can take down a hub or KVM it shares with a keyboard.
        public var backoff: [TimeInterval] = [2, 5, 15, 30, 60]
        /// Plugged back in within this long of the last change, it may be a flapping hub: keep waiting.
        public var settleInterval: TimeInterval = 5
        public var stopTimeout: TimeInterval = 0.5       // longest that stop() may hold up the app
        public var readTimeout: TimeInterval = 0.4
        public var maxConsecutiveFailures = 4
        public init() {}
    }

    public var onStateChange: ((MeterState) -> Void)?
    /// Called on every successful poll, even when the value is unchanged (so consumers know the data is fresh).
    public var onReading: ((MeterReading) -> Void)?

    private let provider: HIDDeviceProvider
    private let timing: Timing
    private let log: CM170Log?
    private let queue = DispatchQueue(label: "cm170.monitor")

    // Queue-confined state.
    private var running = false
    private var session: MeterSession?
    private var failures = 0
    private var generation = 0
    private var silentRounds = 0            // times in a row that it was given up on
    private var lastChange = Date.distantPast
    private var quietUntil = Date.distantPast       // a silent meter is left alone until then, whatever wakes us
    private var lastPublished: MeterState?

    public init(provider: HIDDeviceProvider, timing: Timing = Timing(), log: CM170Log? = nil) {
        self.provider = provider
        self.timing = timing
        self.log = log
    }

    public func start() {
        queue.async {
            guard !self.running else { return }
            self.running = true
            self.provider.onDevicesChanged = { [weak self] in self?.devicesChanged() }
            self.provider.start()
            self.schedule(after: 0)
        }
    }

    /// Waits for the device to be closed, so that it is before the process exits, but only briefly:
    /// macOS can hold a USB request to a stuck meter for seconds, and this is called on the main thread.
    /// The rest then finishes by itself.
    public func stop() {
        let done = DispatchSemaphore(value: 0)
        queue.async {
            self.running = false
            self.generation += 1
            self.provider.onDevicesChanged = nil
            self.closeSession()
            self.provider.stop()
            done.signal()
        }
        _ = done.wait(timeout: .now() + timing.stopTimeout)
    }

    private func devicesChanged() {
        queue.async {
            guard self.running else { return }
            let now = Date(), settled = now.timeIntervalSince(self.lastChange) > self.timing.settleInterval
            self.lastChange = now
            if settled {                                // somebody replugged it: try straight away
                self.silentRounds = 0
                self.quietUntil = .distantPast
            }
            self.schedule(after: 0)
        }
    }

    private var pause: TimeInterval {
        guard !timing.backoff.isEmpty else { return timing.retryInterval }
        return timing.backoff[min(max(silentRounds, 1), timing.backoff.count) - 1]
    }

    /// Plugged in but silent: let go of it and wait, longer each time.
    private func giveUpForNow() {
        closeSession()
        failures = 0
        silentRounds += 1
        quietUntil = Date().addingTimeInterval(pause)
        publish(provider.isDevicePresent ? .notResponding : .disconnected)
        schedule(after: provider.isDevicePresent ? pause : timing.idleInterval)
    }

    private func schedule(after delay: TimeInterval) {
        generation += 1
        let token = generation
        queue.asyncAfter(deadline: .now() + max(0, delay)) { [weak self] in
            guard let self = self, self.running, token == self.generation else { return }
            self.tick()
        }
    }

    private func publish(_ state: MeterState) {
        guard state != lastPublished else { return }
        lastPublished = state
        onStateChange?(state)
    }

    private func closeSession() {
        session?.close()
        session = nil
    }

    private func tick() {
        let started = Date()

        // Device vanished while we had it open.
        if session != nil && !provider.isDevicePresent {
            log?("device removed")
            closeSession()
            failures = 0
            publish(.disconnected)
        }

        if session == nil {
            guard provider.isDevicePresent else {
                failures = 0
                publish(.disconnected)
                schedule(after: timing.idleInterval)
                return
            }
            let quiet = quietUntil.timeIntervalSince(started)
            guard quiet <= 0 else {
                publish(.notResponding)
                schedule(after: quiet)
                return
            }
            switch lastPublished ?? .disconnected {
            case .live, .notResponding: break       // no flicker between the two on every retry
            default: publish(.connecting)
            }
            do {
                let transport = try provider.openDevice()
                session = MeterSession(transport: transport, readTimeout: timing.readTimeout, log: log)
                log?("opened meter, report sizes \(transport.reportSizes)")
            } catch TransportError.accessDenied {
                publish(.accessDenied)
                schedule(after: timing.retryInterval)
                return
            } catch TransportError.noDevice {
                publish(.disconnected)
                schedule(after: timing.idleInterval)
                return
            } catch {
                log?("open failed: \(error)")
                publish(.failed(error.localizedDescription))
                schedule(after: timing.retryInterval)
                return
            }
        }

        guard let session = session else { return }
        do {
            let reading = try session.readMeasurement()
            failures = 0
            silentRounds = 0
            onReading?(reading)
            publish(.live(reading))
        } catch TransportError.disconnected {
            log?("disconnected during read")
            giveUpForNow()
            return
        } catch {
            failures += 1
            log?("poll failed (\(failures)/\(timing.maxConsecutiveFailures)): \(error)")
            // One that has been silent before gets one try each time, not four.
            if failures >= timing.maxConsecutiveFailures || silentRounds > 0 {
                // Mirror the Windows app ("No Connection" after repeated failures),
                // then drop the handle and reopen, which clears any wedged state.
                giveUpForNow()
                return
            }
        }
        schedule(after: timing.pollInterval - Date().timeIntervalSince(started))
    }
}
