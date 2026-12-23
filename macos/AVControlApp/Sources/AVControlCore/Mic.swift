import Foundation

/// A mic button on Today's Plan. The pack, such as OTE 1, shows under the name.
/// Saved as JSON, which plan_annotations.py reads as it is.
public struct Mic: Codable, Identifiable, Equatable {
    public var id = UUID()
    public var name: String
    public var pack: String

    private enum CodingKeys: String, CodingKey { case name, pack }

    public init(name: String = "", pack: String = "") {
        self.name = name
        self.pack = pack
    }

    /// What the server uses until the list is changed. Mirrors plan_annotations.py.
    public static let standard = ["HH1", "HH2", "HH3", "HH4", "WL", "Mac", "LAV 1", "LAV 2", "LAV 3", "Meredith", "Billy"]

    public static func load(_ defaults: UserDefaults = .standard) -> [Mic] {
        let saved = defaults.string(forKey: SettingsKey.mics) ?? ""
        let mics = (try? JSONDecoder().decode([Mic].self, from: Data(saved.utf8))) ?? []
        return mics.isEmpty ? standard.map { Mic(name: $0) } : mics
    }

    public static func save(_ mics: [Mic], _ defaults: UserDefaults = .standard) {
        let named = mics.filter { !$0.name.trimmingCharacters(in: .whitespaces).isEmpty }
        guard !named.isEmpty, let data = try? JSONEncoder().encode(named) else {
            defaults.removeObject(forKey: SettingsKey.mics)
            return
        }
        defaults.set(String(decoding: data, as: UTF8.self), forKey: SettingsKey.mics)
    }
}
