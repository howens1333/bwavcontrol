import SwiftUI
import AppKit
import AVControlCore

struct LogsView: View {
    @ObservedObject var store: LogStore
    @State private var problemsOnly = false
    @State private var follow = true
    @State private var copied = false

    private var visible: [LogEntry] {
        problemsOnly ? store.entries.filter { $0.level >= .warning } : store.entries
    }

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Toggle("Warnings and errors only", isOn: $problemsOnly)
                Toggle("Follow newest", isOn: $follow)
                Spacer()
                Button(copied ? "Copied" : "Copy All") {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(store.plainText(errorsOnly: problemsOnly), forType: .string)
                    copied = true
                    DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { copied = false }
                }
                Button("Show Log File") {
                    NSWorkspace.shared.activateFileViewerSelecting([AppPaths.logFile])
                }
                Button("Clear") { store.clear() }
            }
            .toggleStyle(.checkbox)
            .padding(10)
            Divider()

            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 0) {
                        ForEach(visible) { entry in
                            LogRow(entry: entry).id(entry.id)
                        }
                    }
                    .padding(.vertical, 6)
                }
                .onChange(of: store.entries.count) { _ in
                    if follow, let last = visible.last {
                        proxy.scrollTo(last.id, anchor: .bottom)
                    }
                }
            }
            .background(Color(nsColor: .textBackgroundColor))
        }
        .frame(minWidth: 560, minHeight: 280)
    }
}

private struct LogRow: View {
    let entry: LogEntry

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Text(entry.timestamp).foregroundStyle(.secondary)
            Text(label).fontWeight(.semibold).foregroundStyle(color).frame(width: 44, alignment: .leading)
            Text(entry.text).foregroundStyle(entry.stream == .app ? Color.accentColor : Color.primary)
                .textSelection(.enabled)
            Spacer(minLength: 0)
        }
        .font(.system(size: 12, design: .monospaced))
        .padding(.horizontal, 10)
        .padding(.vertical, 1)
        .background(entry.level == .error ? Color.red.opacity(0.12)
                    : entry.level == .warning ? Color.orange.opacity(0.10) : Color.clear)
    }

    private var label: String {
        switch entry.level {
        case .info: return "info"
        case .warning: return "warn"
        case .error: return "ERROR"
        }
    }

    private var color: Color {
        switch entry.level {
        case .info: return .secondary
        case .warning: return .orange
        case .error: return .red
        }
    }
}
