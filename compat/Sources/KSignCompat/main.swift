import Foundation
import AltSourceKit

// Decode the published source with the exact model used by KSign v1.6.
// A successful decode proves the JSON shape is accepted by KSign's parser;
// it does not replace a real device import test.
let arguments = CommandLine.arguments
guard arguments.count >= 2 else {
    FileHandle.standardError.write(Data("usage: KSignCompat <repo.json URL or path>\n".utf8))
    exit(2)
}

do {
    let location = arguments[1]
    let data: Data
    if location.hasPrefix("http://") || location.hasPrefix("https://") {
        guard let url = URL(string: location) else {
            throw NSError(domain: "KSignCompat", code: 1)
        }
        data = try Data(contentsOf: url)
    } else {
        data = try Data(contentsOf: URL(fileURLWithPath: location))
    }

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
        print("- \(app.currentName) | \(bundle) | v\(version) | \(download)")
    }
} catch {
    FileHandle.standardError.write(Data("KSign decoder FAILED: \(error)\n".utf8))
    exit(1)
}
