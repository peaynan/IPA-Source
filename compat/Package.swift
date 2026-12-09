// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "KSignCompat",
    platforms: [.macOS(.v14)],
    dependencies: [
        .package(path: "../ksign/AltSourceKit")
    ],
    targets: [
        .executableTarget(
            name: "KSignCompat",
            dependencies: [
                .product(name: "AltSourceKit", package: "AltSourceKit")
            ]
        )
    ]
)
