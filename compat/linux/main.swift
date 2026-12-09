import Foundation

// Decode a generated KSign source with the exact ASRepository model from
// KSign v1.6.  This Linux harness strips only `import SwiftUI` and supplies a
// Codable Color shim; the repository/app/version decoding code is unmodified.
let arguments = CommandLine.arguments
guard arguments.count >= 2 else {
    FileHandle.standardError.write(Data("usage: ksign_decode <repo.json>\n".utf8))
    exit(2)
}

do {
    let data = try Data(contentsOf: URL(fileURLWithPath: arguments[1]))
    let repository = try JSONDecoder().decode(ASRepository.self, from: data)
    let apps = repository.apps
    guard !apps.isEmpty else {
        throw NSError(domain: "KSignCompat", code: 2)
    }
    print("KSign decoder OK")
    print("source=\(repository.name ?? "(unnamed)") id=\(repository.id ?? "(none)") apps=\(apps.count)")
    for app in apps {
        let version = app.currentAppVersion?.version ?? app.version ?? "?"
        let bundle = app.id ?? "?"
        let download = app.currentDownloadUrl?.absoluteString ?? "(none)"
        let changelog = app.currentAppVersion?.localizedDescription ?? "(none)"
        let versionDescription = app.versionDescription ?? "(none)"
        print("- \(app.currentName) | \(bundle) | v\(version) | changelog=\(changelog.count) chars | versionDescription=\(versionDescription.count) chars | \(download)")
    }
} catch {
    FileHandle.standardError.write(Data("KSign decoder FAILED: \(error)\n".utf8))
    exit(1)
}
