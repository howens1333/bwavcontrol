import SwiftUI
import AppKit
import Combine
import WebKit
import AVControlCore
import AVControlUpdates

@MainActor
final class ClientModel: NSObject, ObservableObject {
    static let shared = ClientModel()

    enum Phase: Equatable {
        case choosing            // no server yet, or Change Server
        case connecting
        case open
        case unreachable         // keeps trying by itself
    }

    @Published private(set) var phase: Phase = .choosing
    @Published private(set) var server: URL?
    @Published private(set) var saved: URL?          // the file just downloaded, for the note at the bottom
    let browser = ServerBrowser()
    let updates = UpdateManager()
    let sharing: DeviceSharing
    let calls: KidsCalls
    let web: WKWebView

    private static let key = "serverURL"
    private var retry: Task<Void, Never>?
    private var downloads: [ObjectIdentifier: URL] = [:]
    private var cancellables = Set<AnyCancellable>()

    private override init() {
        sharing = DeviceSharing()
        calls = KidsCalls(identifier: sharing.identifier)
        let settings = WKWebViewConfiguration()
        settings.userContentController.addUserScript(WKUserScript(source: calls.pageScript, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        settings.mediaTypesRequiringUserActionForPlayback = []
        settings.applicationNameForUserAgent = "AVControlApp/" + AppInfo.version
        web = WKWebView(frame: .zero, configuration: settings)
        web.allowsBackForwardNavigationGestures = false
        super.init()
        web.navigationDelegate = self
        web.uiDelegate = self
        browser.objectWillChange.sink { [weak self] _ in self?.objectWillChange.send() }.store(in: &cancellables)
        updates.objectWillChange.sink { [weak self] _ in self?.objectWillChange.send() }.store(in: &cancellables)
        calls.objectWillChange.sink { [weak self] _ in self?.objectWillChange.send() }.store(in: &cancellables)
        sharing.objectWillChange.sink { [weak self] _ in self?.objectWillChange.send() }.store(in: &cancellables)
        // First launch: if there is exactly one server, open it without asking.
        browser.$servers
            .debounce(for: .seconds(1.5), scheduler: RunLoop.main)
            .sink { [weak self] found in
                guard let self, self.server == nil, self.phase == .choosing, found.count == 1 else { return }
                self.connect(to: found[0].url)
            }
            .store(in: &cancellables)
    }

    func start() {
        browser.start()
        calls.start()
        if let text = UserDefaults.standard.string(forKey: Self.key), let url = URL(string: text) { connect(to: url) }
    }

    func connect(to url: URL) {
        server = url
        UserDefaults.standard.set(url.absoluteString, forKey: Self.key)
        phase = .connecting
        sharing.serverChanged(to: url)
        calls.serverChanged(to: url)
        load()
    }

    func changeServer() {
        retry?.cancel()
        phase = .choosing
    }

    func cancelChange() {
        guard server != nil else { return }
        phase = .connecting
        load()
    }

    func goHome() { if phase == .open { load() } }

    func reload() {
        guard phase == .open else { if server != nil { phase = .connecting; load() }; return }
        web.reloadFromOrigin()
    }

    func showSaved() {
        if let saved { NSWorkspace.shared.activateFileViewerSelecting([saved]) }
        saved = nil
    }

    private func load() {
        retry?.cancel()
        guard let server else { return }
        web.load(URLRequest(url: server, timeoutInterval: 10))
    }

    private func failed(_ error: Error) {
        let error = error as NSError
        // Stopped on purpose: a newer page load, or a click that became a download.
        if error.domain == NSURLErrorDomain && error.code == NSURLErrorCancelled { return }
        if error.domain == "WebKitErrorDomain" && error.code == 102 { return }
        guard phase != .choosing else { return }
        phase = .unreachable
        retry?.cancel()
        retry = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 5_000_000_000)
            if !Task.isCancelled { self?.load() }
        }
    }

    private func note(_ file: URL) {
        saved = file
        Task { [weak self] in
            try? await Task.sleep(nanoseconds: 12_000_000_000)
            if self?.saved == file { self?.saved = nil }
        }
    }
}

// MARK: - Pages

extension ClientModel: WKNavigationDelegate {
    func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) {
        if phase != .choosing { phase = .open }
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { failed(error) }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { load() }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if action.shouldPerformDownload { decisionHandler(.download); return }
        // Clicked links to anywhere else belong in the normal browser. Only clicks:
        // the server's own page must never be sent there.
        if action.navigationType == .linkActivated, action.targetFrame?.isMainFrame == true, let url = action.request.url,
           url.scheme == "http" || url.scheme == "https", !ServerAddress.sameHost(url, server) {
            NSWorkspace.shared.open(url)
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse, decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        // A file the server means to be saved is saved, even one a page could show
        // (a CSV): shown here, it would fill the window with no way back.
        let headers = response.response as? HTTPURLResponse
        let attached = headers?.value(forHTTPHeaderField: "Content-Disposition")?.lowercased().hasPrefix("attachment") ?? false
        decisionHandler(attached || !response.canShowMIMEType ? .download : .allow)
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) { download.delegate = self }
    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) { download.delegate = self }
}

// MARK: - Saving files (sermon MP3s, ProPresenter bundles, sound level CSVs)

extension ClientModel: WKDownloadDelegate {
    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        let folder = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask)[0]
        let name = suggestedFilename as NSString
        var file = folder.appendingPathComponent(suggestedFilename), copy = 2
        while FileManager.default.fileExists(atPath: file.path) {
            file = folder.appendingPathComponent("\(name.deletingPathExtension) \(copy)").appendingPathExtension(name.pathExtension)
            copy += 1
        }
        downloads[ObjectIdentifier(download)] = file
        completionHandler(file)
    }

    func downloadDidFinish(_ download: WKDownload) {
        if let file = downloads.removeValue(forKey: ObjectIdentifier(download)) { note(file) }
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        downloads.removeValue(forKey: ObjectIdentifier(download))
        let alert = NSAlert()
        alert.messageText = "The file couldn’t be saved"
        alert.informativeText = error.localizedDescription
        alert.runModal()
    }
}

// MARK: - Things a browser normally does for a page

extension ClientModel: WKUIDelegate {
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.begin { completionHandler($0 == .OK ? panel.urls : nil) }
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url, url.scheme == "http" || url.scheme == "https" { NSWorkspace.shared.open(url) }
        return nil
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.runModal()
        completionHandler()
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancel")
        completionHandler(alert.runModal() == .alertFirstButtonReturn)
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String, defaultText: String?, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (String?) -> Void) {
        let alert = NSAlert(), field = NSTextField(frame: NSRect(x: 0, y: 0, width: 320, height: 24))
        field.stringValue = defaultText ?? ""
        alert.messageText = prompt
        alert.accessoryView = field
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancel")
        alert.window.initialFirstResponder = field
        completionHandler(alert.runModal() == .alertFirstButtonReturn ? field.stringValue : nil)
    }
}
