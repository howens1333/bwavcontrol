import AVFoundation
import Combine
import CoreImage
import Foundation
import ImageIO
import Network

/// Shared secret between this app and the server it launches, new every launch.
public enum LiveFeed {
    public static let token = UUID().uuidString

    /// Only ever use the switcher. Never fall back to a Mac's own camera.
    public static func isSwitcher(name: String) -> Bool {
        let lower = name.lowercased()
        return lower.contains("atem") || lower.contains("blackmagic")
    }

    /// One message to live_feed.py: type byte, 4-byte big-endian length, payload.
    public static func message(_ type: Character, _ payload: Data) -> Data {
        var data = Data(String(type).utf8)
        var length = UInt32(payload.count).bigEndian
        withUnsafeBytes(of: &length) { data.append(contentsOf: $0) }
        data.append(payload)
        return data
    }
}

/// Captures the ATEM's USB video and sends small JPEG frames to the local
/// server, which hands them to the touchscreens (live_feed.py, live.html).
///
/// A 2-second timer keeps it alive: it finds the ATEM when it is plugged in,
/// restarts capture if frames stop, and reconnects when the server restarts.
/// Everything except `summary` is used only on `queue`.
public final class ProgramFeed: NSObject, ObservableObject, @unchecked Sendable {

    public enum Status: String {
        case starting
        case noDevice = "no-device"
        case noPermission = "no-permission"
        case noVideo = "no-video"
        case live

        public var title: String {
            switch self {
            case .starting: return "Starting…"
            case .noDevice: return "ATEM not on USB"
            case .noPermission: return "Camera access is off"
            case .noVideo: return "No picture from ATEM"
            case .live: return "Live"
            }
        }
    }

    @Published public private(set) var summary: Status = .starting

    private let queue = DispatchQueue(label: "app.bwavcontrol.program-feed")
    private let framesPerSecond = 15.0
    private let outputWidth: CGFloat = 960

    private var timer: DispatchSourceTimer?
    private var status: Status = .starting
    private var askedForAccess = false

    private var session: AVCaptureSession?
    private var device: AVCaptureDevice?
    private var sessionStarted = Date.distantPast
    private var lastFrame = Date.distantPast
    private var lastSentTime = -1.0
    private let context = CIContext(options: [.cacheIntermediates: false])
    private let colorSpace = CGColorSpace(name: CGColorSpace.sRGB)!

    private var connection: NWConnection?
    private var connected = false
    private var sending = false

    public func start() {
        queue.async {
            guard self.timer == nil else { return }
            let timer = DispatchSource.makeTimerSource(queue: self.queue)
            timer.schedule(deadline: .now() + 1, repeating: 2)
            timer.setEventHandler { [weak self] in self?.tick() }
            self.timer = timer
            timer.resume()
        }
    }

    // MARK: - Upkeep

    private func tick() {
        updateCapture()
        if connection == nil { connect() }
        send(LiveFeed.message("S", Data(status.rawValue.utf8)))
    }

    private func setStatus(_ new: Status) {
        guard new != status else { return }
        status = new
        DispatchQueue.main.async { self.summary = new }
    }

    private func updateCapture() {
        if let device = device, session != nil {
            let quiet = Date().timeIntervalSince(max(lastFrame, sessionStarted))
            if device.isConnected && quiet < 6 {
                if quiet > 2 { setStatus(.noVideo) }
                return
            }
            stopCapture()
        }

        guard let found = findSwitcher() else { setStatus(.noDevice); return }

        // Ask for camera access only once an ATEM is actually plugged in.
        switch AVCaptureDevice.authorizationStatus(for: .video) {
        case .authorized:
            startCapture(found)
        case .notDetermined:
            setStatus(.noPermission)
            if !askedForAccess {
                askedForAccess = true
                AVCaptureDevice.requestAccess(for: .video) { _ in }
            }
        default:
            setStatus(.noPermission)
        }
    }

    private func findSwitcher() -> AVCaptureDevice? {
        let types: [AVCaptureDevice.DeviceType]
        if #available(macOS 14.0, *) { types = [.external] } else { types = [.externalUnknown] }
        return AVCaptureDevice.DiscoverySession(deviceTypes: types, mediaType: .video, position: .unspecified)
            .devices.first { LiveFeed.isSwitcher(name: $0.localizedName) }
    }

    // MARK: - Capture

    private func startCapture(_ device: AVCaptureDevice) {
        let session = AVCaptureSession()
        guard let input = try? AVCaptureDeviceInput(device: device), session.canAddInput(input) else {
            setStatus(.noVideo)
            return
        }
        let output = AVCaptureVideoDataOutput()
        output.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
        output.alwaysDiscardsLateVideoFrames = true
        output.setSampleBufferDelegate(self, queue: queue)
        guard session.canAddOutput(output) else {
            setStatus(.noVideo)
            return
        }
        session.beginConfiguration()
        session.addInput(input)
        session.addOutput(output)
        session.commitConfiguration()

        self.session = session
        self.device = device
        sessionStarted = Date()
        lastSentTime = -1
        setStatus(.starting)
        session.startRunning()
    }

    private func stopCapture() {
        session?.stopRunning()
        session = nil
        device = nil
        setStatus(.noVideo)
    }

    // MARK: - Connection to the local server

    private func connect() {
        guard let port = NWEndpoint.Port(rawValue: UInt16(AppPaths.serverPort)) else { return }
        let new = NWConnection(host: "127.0.0.1", port: port, using: .tcp)
        connection = new
        connected = false
        sending = false
        new.stateUpdateHandler = { [weak self, weak new] state in
            guard let self = self, let new = new, self.connection === new else { return }
            switch state {
            case .ready:
                self.connected = true
                let head = "POST /api/live/ingest HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                    + "X-AVControl-Token: \(LiveFeed.token)\r\n\r\n"
                self.send(Data(head.utf8))
            case .waiting, .failed, .cancelled:
                self.disconnect()        // the server isn't up; the next tick retries
            default:
                break
            }
        }
        new.start(queue: queue)
    }

    private func disconnect() {
        let old = connection
        connection = nil
        connected = false
        sending = false
        old?.cancel()
    }

    /// Returns at once. Frames are skipped while the previous send is still going.
    private func send(_ data: Data) {
        guard connected, let connection = connection else { return }
        sending = true
        connection.send(content: data, completion: .contentProcessed { [weak self, weak connection] error in
            guard let self = self, let connection = connection, self.connection === connection else { return }
            self.sending = false
            if error != nil { self.disconnect() }
        })
    }
}

extension ProgramFeed: AVCaptureVideoDataOutputSampleBufferDelegate {
    public func captureOutput(_ output: AVCaptureOutput, didOutput sampleBuffer: CMSampleBuffer,
                              from connection: AVCaptureConnection) {
        guard session != nil, let pixels = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
        lastFrame = Date()
        setStatus(.live)

        let time = CMSampleBufferGetPresentationTimeStamp(sampleBuffer).seconds
        let elapsed = time - lastSentTime
        if elapsed >= 0 && elapsed < 0.9 / framesPerSecond { return }
        guard connected, !sending else { return }
        lastSentTime = time

        let image = CIImage(cvPixelBuffer: pixels)
        let scale = min(1, outputWidth / image.extent.width)
        let small = image.transformed(by: CGAffineTransform(scaleX: scale, y: scale))
        let quality = CIImageRepresentationOption(rawValue: kCGImageDestinationLossyCompressionQuality as String)
        guard let jpeg = context.jpegRepresentation(of: small, colorSpace: colorSpace, options: [quality: 0.7]) else { return }
        send(LiveFeed.message("F", jpeg))
    }
}
