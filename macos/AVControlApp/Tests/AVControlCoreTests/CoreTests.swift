import XCTest
@testable import AVControlCore
import SoundMeter

final class LogClassifierTests: XCTestCase {
    func testAccessLogSuccessIsInfo() {
        let line = #"192.168.0.20 - - [20/Dec/2026 10:00:00] "GET /index.html HTTP/1.1" 200 -"#
        XCTAssertEqual(LogClassifier.level(for: line), .info)
    }
    func testClientErrorIsWarning() {
        XCTAssertEqual(LogClassifier.level(for: #""GET /nope HTTP/1.1" 404 -"#), .warning)
        XCTAssertEqual(LogClassifier.level(for: "127.0.0.1 - - [x] code 404, message File not found"), .warning)
    }
    func testServerErrorIsError() {
        XCTAssertEqual(LogClassifier.level(for: #""GET /api/pco/plan HTTP/1.1" 500 -"#), .error)
    }
    func testPathContainingErrorWordIsNotAnError() {
        XCTAssertEqual(LogClassifier.level(for: #""GET /error.html HTTP/1.1" 200 -"#), .info)
    }
    func testApplicationMessages() {
        XCTAssertEqual(LogClassifier.level(for: "PCO Error: URLError(...)"), .error)
        XCTAssertEqual(LogClassifier.level(for: "OSError: [Errno 48] Address already in use"), .error)
        XCTAssertEqual(LogClassifier.level(for: "Companion proxy error: ConnectionRefusedError()"), .error)
        XCTAssertEqual(LogClassifier.level(for: "AV controller running at http://0.0.0.0:8080"), .info)
    }
}

final class LogStoreTests: XCTestCase {
    private func drain() {
        let done = expectation(description: "main queue drained")
        DispatchQueue.main.async { done.fulfill() }
        wait(for: [done], timeout: 2)
    }

    func testTracebackLinesAreAllErrors() {
        let store = LogStore()
        store.append(line: "Traceback (most recent call last):", stream: .stderr)
        store.append(line: #"  File "server.py", line 1, in <module>"#, stream: .stderr)
        store.append(line: "ValueError: boom", stream: .stderr)
        store.append(line: "after", stream: .stdout)
        drain()
        XCTAssertEqual(store.entries.map(\.level), [.error, .error, .error, .info])
    }

    func testSecretsAreRedacted() {
        let store = LogStore()
        store.setRedactions(["super-secret-token"])
        store.append(line: "Authorization failed for super-secret-token", stream: .stderr)
        drain()
        XCTAssertFalse(store.entries[0].text.contains("super-secret-token"))
    }

    func testEntriesAreCapped() {
        let store = LogStore()
        for i in 0..<(LogStore.maxEntries + 50) { store.append(line: "line \(i)", stream: .stdout) }
        drain()
        XCTAssertEqual(store.entries.count, LogStore.maxEntries)
        XCTAssertEqual(store.entries.last?.text, "line \(LogStore.maxEntries + 49)")
    }
}

final class LineBufferTests: XCTestCase {
    func testSplitsAcrossChunksAndFlushesRemainder() {
        var lines: [String] = []
        let buffer = LineBuffer { lines.append($0) }
        buffer.append(Data("hel".utf8))
        buffer.append(Data("lo\nwor".utf8))
        buffer.append(Data("ld\r\npartial".utf8))
        XCTAssertEqual(lines, ["hello", "world"])
        buffer.flush()
        XCTAssertEqual(lines, ["hello", "world", "partial"])
    }
}

final class NetworkAddressTests: XCTestCase {
    private func a(_ i: String, _ ip: String) -> LANAddress { LANAddress(interface: i, ip: ip) }

    func testPrefersSystemPrimaryInterface() {
        let list = [a("en0", "192.168.0.100"), a("en1", "10.0.0.5")]
        XCTAssertEqual(NetworkAddress.choose(from: list, primaryInterface: "en1")?.ip, "10.0.0.5")
    }
    func testIgnoresVPNAndLinkLocalAndLoopback() {
        let list = [a("utun3", "10.8.0.2"), a("en0", "169.254.10.10"), a("lo0", "127.0.0.1"), a("en0", "192.168.0.100")]
        XCTAssertEqual(NetworkAddress.choose(from: list, primaryInterface: "utun3")?.ip, "192.168.0.100")
    }
    func testFallsBackToLowestEthernetWithPrivateAddress() {
        let list = [a("en5", "192.168.1.9"), a("en0", "192.168.0.100"), a("bridge100", "192.168.64.1")]
        XCTAssertEqual(NetworkAddress.choose(from: list, primaryInterface: nil)?.interface, "en0")
    }
    func testNilWhenNothingUsable() {
        XCTAssertNil(NetworkAddress.choose(from: [a("lo0", "127.0.0.1"), a("awdl0", "169.254.1.1")], primaryInterface: nil))
    }
}

final class UptimeFormatterTests: XCTestCase {
    func testFormats() {
        XCTAssertEqual(UptimeFormatter.string(from: 0), "0s")
        XCTAssertEqual(UptimeFormatter.string(from: 65), "1m 05s")
        XCTAssertEqual(UptimeFormatter.string(from: 3725), "1h 02m 05s")
        XCTAssertEqual(UptimeFormatter.string(from: 90_061), "1d 1h 01m")
        XCTAssertEqual(UptimeFormatter.string(from: -5), "0s")
    }
}

final class CredentialStoreTests: XCTestCase {
    private var directory: URL!
    private var original: URL!

    override func setUp() {
        original = CredentialStore.fileURL
        directory = FileManager.default.temporaryDirectory.appendingPathComponent("avcontrol-cred-\(UUID().uuidString)")
        CredentialStore.fileURL = directory.appendingPathComponent("credentials.json")
    }

    override func tearDown() {
        CredentialStore.fileURL = original
        try? FileManager.default.removeItem(at: directory)
    }

    func testRoundTripAndHasValue() throws {
        XCTAssertFalse(CredentialStore.hasValue(.clientID))
        try CredentialStore.save("id-123", for: .clientID)
        try CredentialStore.save("tok-456", for: .personalAccessToken)
        XCTAssertEqual(CredentialStore.read(.clientID), "id-123")
        XCTAssertEqual(CredentialStore.read(.personalAccessToken), "tok-456")
        try CredentialStore.save("id-789", for: .clientID)   // overwrite keeps the other
        XCTAssertEqual(CredentialStore.read(.clientID), "id-789")
        XCTAssertEqual(CredentialStore.read(.personalAccessToken), "tok-456")
    }

    func testFileIsPrivate() throws {
        try CredentialStore.save("secret", for: .personalAccessToken)
        let file = try FileManager.default.attributesOfItem(atPath: CredentialStore.fileURL.path)
        let folder = try FileManager.default.attributesOfItem(atPath: directory.path)
        XCTAssertEqual((file[.posixPermissions] as? NSNumber)?.intValue, 0o600)
        XCTAssertEqual((folder[.posixPermissions] as? NSNumber)?.intValue, 0o700)
    }

    func testDelete() throws {
        try CredentialStore.save("x", for: .clientID)
        CredentialStore.delete(.clientID)
        XCTAssertNil(CredentialStore.read(.clientID))
    }
}

final class LiveFeedTests: XCTestCase {
    func testOnlyTheSwitcherIsUsed() {
        XCTAssertTrue(LiveFeed.isSwitcher(name: "Blackmagic Design"))
        XCTAssertTrue(LiveFeed.isSwitcher(name: "ATEM SDI"))
        XCTAssertFalse(LiveFeed.isSwitcher(name: "FaceTime HD Camera"))
        XCTAssertFalse(LiveFeed.isSwitcher(name: "iPhone Camera"))
    }
    func testMessageFraming() {
        XCTAssertEqual(DeviceLink.message("S", Data("live".utf8)),
                       Data([0x53, 0, 0, 0, 4]) + Data("live".utf8))
    }
}

final class DeviceTests: XCTestCase {
    func testLinkRequest() {
        let target = DeviceLink.Target(server: URL(string: "http://booth-mac.local:8080/")!,
                                       headers: ["X-AVControl-Key": "abc\r\nX-Evil: 1", "X-AVControl-Device": "id"])
        XCTAssertEqual(String(decoding: DeviceLink.request(for: target), as: UTF8.self),
                       "POST /api/devices/link HTTP/1.1\r\nHost: booth-mac.local\r\nX-AVControl-Device: id\r\nX-AVControl-Key: abcX-Evil: 1\r\n\r\n")
    }

    func testMeterFrame() throws {
        var frame = [UInt8](repeating: 0, count: 32)
        frame[0] = 2; frame[31] = 3; frame[1] = 0x08 | 0x80; frame[5] = 0x03; frame[6] = 0x4B
        let reading = try MeterReading(frame: frame)
        XCTAssertEqual(reading.decibels, 84.3, accuracy: 0.001)
        XCTAssertEqual(reading.unit, "dBA")
        XCTAssertEqual(reading.timeWeighting, .slow)
        XCTAssertTrue(reading.isOverRange)
        XCTAssertThrowsError(try MeterReading(frame: Array(frame.dropLast())))
    }

    func testMeterDeliversReadings() {
        let monitor = MeterMonitor(provider: SimulatedMeterProvider())
        let got = expectation(description: "readings")
        got.expectedFulfillmentCount = 3
        got.assertForOverFulfill = false
        monitor.onReading = { _ in got.fulfill() }
        monitor.start()
        wait(for: [got], timeout: 5)
        monitor.stop()
    }
}

final class ServerAddressTests: XCTestCase {
    func testTypedAddresses() {
        XCTAssertEqual(ServerAddress.url(from: "192.168.0.100")?.absoluteString, "http://192.168.0.100:8080/")
        XCTAssertEqual(ServerAddress.url(from: " booth-mac.local:9000 ")?.absoluteString, "http://booth-mac.local:9000/")
        XCTAssertEqual(ServerAddress.url(from: "http://192.168.0.100:8080/plan.html")?.absoluteString, "http://192.168.0.100:8080/")
        XCTAssertEqual(ServerAddress.url(from: "https://av.example.com")?.absoluteString, "https://av.example.com/")
    }
    func testNonsenseIsRejected() {
        for text in ["", "   ", "two words", "file:///etc/passwd", "http://", "http://me:pw@host"] {
            XCTAssertNil(ServerAddress.url(from: text), text)
        }
    }
    func testSameHostIgnoresCapitals() {
        let server = ServerAddress.url(from: "Booth-Mac.local:8080")
        XCTAssertTrue(ServerAddress.sameHost(URL(string: "http://booth-mac.local:8080/guides.html"), server))
        XCTAssertTrue(ServerAddress.sameHost(URL(string: "http://booth-mac.local./"), server))
        XCTAssertFalse(ServerAddress.sameHost(URL(string: "https://example.com/"), server))
        XCTAssertFalse(ServerAddress.sameHost(nil, nil))
    }
    func testLabel() {
        XCTAssertEqual(ServerAddress.label(for: URL(string: "http://192.168.0.100:8080/")!), "192.168.0.100:8080")
    }
}

final class GuidesFolderTests: XCTestCase {
    func testMoreFoldersRoundTrip() throws {
        let name = "GuidesFolderTests"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        XCTAssertEqual(GuidesFolder.load(defaults), [])
        let folders = [GuidesFolder(path: "/Users/av/OneDrive/Training"), GuidesFolder(path: "/Users/av/Project Summaries")]
        XCTAssertEqual(folders.map(\.name), ["Training", "Project Summaries"])
        GuidesFolder.save(folders, defaults)
        XCTAssertEqual(GuidesFolder.load(defaults), folders)
        GuidesFolder.save([], defaults)
        XCTAssertNil(defaults.string(forKey: SettingsKey.guidesMoreFolders))
    }
}

final class MicTests: XCTestCase {
    func testListRoundTrip() throws {
        let name = "MicTests"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        XCTAssertEqual(Mic.load(defaults).map(\.name), Mic.standard)
        Mic.save([Mic(name: "HH1"), Mic(name: "Guest", pack: "OTE 1"), Mic(name: " ")], defaults)
        XCTAssertEqual(Mic.load(defaults).map(\.name), ["HH1", "Guest"])
        XCTAssertEqual(Mic.load(defaults).map(\.pack), ["", "OTE 1"])
        Mic.save([], defaults)
        XCTAssertEqual(Mic.load(defaults).map(\.name), Mic.standard)
    }
}

final class RoomTests: XCTestCase {
    func testMacsWithoutTheSettingStayTheAuditorium() {
        let defaults = UserDefaults(suiteName: "RoomTests")!
        defaults.removePersistentDomain(forName: "RoomTests")
        XCTAssertEqual(Room.current(defaults), .auditorium)
        defaults.set("something else", forKey: SettingsKey.room)
        XCTAssertEqual(Room.current(defaults), .auditorium)
        defaults.set("kids", forKey: SettingsKey.room)
        XCTAssertEqual(Room.current(defaults), .kids)
    }

    func testKidsRoomNeverPointsAtTheAuditoriumsCompanion() {
        XCTAssertEqual(Room.kids.companionHost, "127.0.0.1")
        XCTAssertEqual(Room.auditorium.companionHost, ServerDefaults.companionHost)
    }
}

/// A CM170 whose USB is stuck: it is there and opens, but refuses every request (seen December 2026).
private final class StuckMeter: HIDDeviceProvider, HIDTransport {
    let reportSizes = HIDReportSizes.holtekDefault
    var onDevicesChanged: (() -> Void)?
    private let lock = NSLock()
    private var opens = 0, requests = 0, present = true
    private let holds: TimeInterval
    private var working: HIDTransport?

    init(holds: TimeInterval = 0) { self.holds = holds }
    private func locked<T>(_ body: () -> T) -> T { lock.lock(); defer { lock.unlock() }; return body() }
    var openCount: Int { locked { opens } }
    var requestCount: Int { locked { requests } }
    var isDevicePresent: Bool { locked { present } }
    func set(present new: Bool) { locked { present = new }; onDevicesChanged?() }
    func recover() { locked { working = SimulatedMeterTransport(levelTenths: { 700 }) } }

    func start() { onDevicesChanged?() }
    func stop() {}
    func openDevice() throws -> HIDTransport { locked { opens += 1; return working ?? self } }
    func sendFeatureReport(_ bytes: [UInt8]) throws {
        locked { requests += 1 }
        if holds > 0 { Thread.sleep(forTimeInterval: holds) }
        throw TransportError.ioFailure(code: Int32(bitPattern: 0xE000_5000))
    }
    func sendOutputReport(_ bytes: [UInt8]) throws { throw TransportError.timeout }
    func flushInputReports() {}
    func receiveInputReport(timeout: TimeInterval) throws -> [UInt8] { throw TransportError.timeout }
    func close() {}
}

final class StuckMeterTests: XCTestCase {
    private func timing(_ backoff: [TimeInterval], settle: TimeInterval = 5) -> MeterMonitor.Timing {
        var t = MeterMonitor.Timing()
        t.pollInterval = 0.02; t.idleInterval = 0.05; t.retryInterval = 0.02
        t.backoff = backoff; t.settleInterval = settle; t.stopTimeout = 0.3
        return t
    }

    func testWaitsLongerEachTimeInsteadOfAskingNonstop() {
        let meter = StuckMeter(), monitor = MeterMonitor(provider: meter, timing: timing([0.1, 0.3, 30]))
        let silent = expectation(description: "says so"); silent.assertForOverFulfill = true    // once, without flickering
        monitor.onStateChange = { if $0 == .notResponding { silent.fulfill() } }
        monitor.start()
        wait(for: [silent], timeout: 5)
        Thread.sleep(forTimeInterval: 2)
        XCTAssertEqual(meter.openCount, 3)                  // at once, after 0.1 and after 0.3; then a long wait
        XCTAssertLessThanOrEqual(meter.requestCount, 24)    // 4 polls, then 1 and 1, each tried 4 times
        monitor.stop()
    }

    func testStoppingNeverHoldsUpTheApp() {
        let meter = StuckMeter(holds: 2), monitor = MeterMonitor(provider: meter, timing: timing([1]))
        monitor.start()
        while meter.requestCount == 0 { Thread.sleep(forTimeInterval: 0.01) }
        let started = Date()
        monitor.stop()
        XCTAssertLessThan(Date().timeIntervalSince(started), 1)
    }

    func testPluggingItBackInTriesAtOnceAndRecovers() {
        let meter = StuckMeter(), monitor = MeterMonitor(provider: meter, timing: timing([60], settle: 0.2))
        let silent = expectation(description: "silent"), live = expectation(description: "live")
        live.assertForOverFulfill = false
        monitor.onStateChange = { if $0 == .notResponding { silent.fulfill() } }
        monitor.onReading = { _ in live.fulfill() }
        monitor.start()
        wait(for: [silent], timeout: 5)
        Thread.sleep(forTimeInterval: 0.3)
        meter.set(present: false)
        meter.recover()
        Thread.sleep(forTimeInterval: 0.3)
        meter.set(present: true)
        wait(for: [live], timeout: 5)
        monitor.stop()
    }

    func testAFlappingHubDoesNotCutTheWaitShort() {
        let meter = StuckMeter(), monitor = MeterMonitor(provider: meter, timing: timing([600], settle: 600))
        let silent = expectation(description: "silent")
        monitor.onStateChange = { if $0 == .notResponding { silent.fulfill() } }
        monitor.start()
        wait(for: [silent], timeout: 5)
        monitor.onStateChange = nil
        for _ in 0..<5 { meter.set(present: false); Thread.sleep(forTimeInterval: 0.05); meter.set(present: true); Thread.sleep(forTimeInterval: 0.05) }
        Thread.sleep(forTimeInterval: 0.3)
        XCTAssertEqual(meter.openCount, 1)
        monitor.stop()
    }
}
