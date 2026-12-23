// swift-tools-version: 5.9
import PackageDescription

// AVControlCore: everything that is not UI (process manager, logs, network,
// credentials). AVControlUpdates: auto-update, shared by both apps.
// AVControl: Control Server, the menu bar app that runs the server.
// AVControlClient: Control, the window onto it for the other Macs.
let package = Package(
    name: "AVControl",
    platforms: [.macOS(.v13)],
    dependencies: [
        // Auto-update. Pinned to an exact, reviewed release.
        .package(url: "https://github.com/sparkle-project/Sparkle", exact: "2.10.1"),
    ],
    targets: [
        // The Galaxy Audio CM170 over USB, from the CM170 Meter app.
        .target(name: "SoundMeter", path: "Sources/SoundMeter", exclude: ["PROTOCOL.md"]),
        .target(name: "AVControlCore", dependencies: ["SoundMeter"], path: "Sources/AVControlCore"),
        .executableTarget(
            name: "AVControl",
            dependencies: ["AVControlCore", "AVControlUpdates"],
            path: "Sources/AVControl"
        ),
        .executableTarget(
            name: "AVControlClient",
            dependencies: ["AVControlCore", "AVControlUpdates"],
            path: "Sources/AVControlClient"
        ),
        .target(
            name: "AVControlUpdates",
            dependencies: [.product(name: "Sparkle", package: "Sparkle")],
            path: "Sources/AVControlUpdates"
        ),
        .testTarget(
            name: "AVControlCoreTests",
            dependencies: ["AVControlCore", "SoundMeter"],
            path: "Tests/AVControlCoreTests"
        ),
    ]
)
