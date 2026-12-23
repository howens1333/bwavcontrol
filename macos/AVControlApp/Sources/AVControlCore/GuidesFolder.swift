import Foundation

/// Another folder of PDFs for the Guides page, such as Training. Each one is a
/// tab there. Saved as JSON, which guides_folder.py reads as it is.
public struct GuidesFolder: Codable, Identifiable, Equatable {
    public var name: String
    public var path: String
    public var id: String { path }

    public init(path: String) {
        self.path = path
        self.name = (path as NSString).lastPathComponent
    }

    public static func load(_ defaults: UserDefaults = .standard) -> [GuidesFolder] {
        let saved = defaults.string(forKey: SettingsKey.guidesMoreFolders) ?? ""
        return (try? JSONDecoder().decode([GuidesFolder].self, from: Data(saved.utf8))) ?? []
    }

    public static func save(_ folders: [GuidesFolder], _ defaults: UserDefaults = .standard) {
        guard !folders.isEmpty, let data = try? JSONEncoder().encode(folders) else {
            defaults.removeObject(forKey: SettingsKey.guidesMoreFolders)
            return
        }
        defaults.set(String(decoding: data, as: UTF8.self), forKey: SettingsKey.guidesMoreFolders)
    }
}
