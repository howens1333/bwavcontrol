// swift-tools-version: 5.9
import PackageDescription

// AVControlCore: everything that is not UI (process manager, logs, network,
// Keychain). AVControl: the SwiftUI menu bar app that uses it.
let package = Package(
    name: "AVControl",
    platforms: [.macOS(.v13)],
    targets: [
        .target(name: "AVControlCore", path: "Sources/AVControlCore"),
        .executableTarget(
            name: "AVControl",
            dependencies: ["AVControlCore"],
            path: "Sources/AVControl"
        ),
        .testTarget(
            name: "AVControlCoreTests",
            dependencies: ["AVControlCore"],
            path: "Tests/AVControlCoreTests"
        ),
    ]
)
