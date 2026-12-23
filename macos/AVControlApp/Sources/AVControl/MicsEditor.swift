import SwiftUI
import AVControlCore

/// The sheet behind Configuration, Mics.
struct MicsEditor: View {
    @Binding var mics: [Mic]
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Edit Mics").font(.headline)
            Text("Drag to put them in the order you want on the touchscreens. The pack shows under the name.")
                .font(.caption).foregroundStyle(.secondary)
            List {
                ForEach($mics) { $mic in
                    HStack {
                        Image(systemName: "line.3.horizontal").foregroundStyle(.secondary)
                        TextField("Name", text: $mic.name, prompt: Text("Name"))
                        TextField("Pack", text: $mic.pack, prompt: Text("Pack (optional)"))
                            .frame(width: 130)
                        Button {
                            mics.removeAll { $0.id == mic.id }
                        } label: {
                            Image(systemName: "minus.circle")
                        }
                        .buttonStyle(.borderless)
                        .accessibilityLabel("Remove \(mic.name)")
                    }
                    .labelsHidden()
                    .textFieldStyle(.roundedBorder)
                }
                .onMove { mics.move(fromOffsets: $0, toOffset: $1) }
            }
            .frame(height: 360)
            HStack {
                Button("Add Mic") { mics.append(Mic()) }
                Spacer()
                Button("Done") { dismiss() }.keyboardShortcut(.defaultAction)
            }
        }
        .padding(20)
        .frame(width: 440)
    }
}
