// swift-tools-version: 5.9
import PackageDescription

// AVControlCore: everything that is not UI (process manager, logs, network,
// Keychain). AVControl: the SwiftUI menu bar app that uses it.
let package = Package(
    name: "AVControl",
    platforms: [.macOS(.v13)],
    dependencies: [
        // Auto-update. Pinned to an exact, reviewed release.
        .package(url: "https://github.com/sparkle-project/Sparkle", exact: "2.10.1"),
    ],
    targets: [
        .target(name: "AVControlCore", path: "Sources/AVControlCore"),
        .executableTarget(
            name: "AVControl",
            dependencies: [
                "AVControlCore",
                .product(name: "Sparkle", package: "Sparkle"),
            ],
            path: "Sources/AVControl"
        ),
        .testTarget(
            name: "AVControlCoreTests",
            dependencies: ["AVControlCore"],
            path: "Tests/AVControlCoreTests"
        ),
    ]
)
