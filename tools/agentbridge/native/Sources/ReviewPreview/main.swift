import AppKit
import ReviewInterface
import ReviewModel

/// Writes one PNG per synthetic state and appearance.
@MainActor
func renderAll(into directory: URL) throws {
    try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    let formatter = ExpiryFormatter(locale: Locale(identifier: "en_GB"), timeZone: .gmt)
    for state in SyntheticReview.allCases {
        for appearance in ReviewSnapshot.appearances.prefix(2) {
            let controller = ReviewViewController(
                request: state.request,
                clock: { SyntheticReview.referenceDate },
                formatter: formatter
            )
            let window = ReviewSnapshot.window(for: controller, appearance: appearance.value)
            guard let png = ReviewSnapshot.bitmap(of: window)?.representation(using: .png, properties: [:]) else {
                throw CocoaError(.fileWriteUnknown)
            }
            try png.write(to: directory.appending(path: "\(state.rawValue)-\(appearance.name).png"))
        }
    }
}

let arguments = Array(CommandLine.arguments.dropFirst())
let application = NSApplication.shared
switch arguments.count {
case 0:
    let delegate = PreviewApp()
    application.delegate = delegate
    application.setActivationPolicy(.regular)
    application.run()
case 2 where arguments[0] == "--render":
    try renderAll(into: URL(filePath: arguments[1], directoryHint: .isDirectory))
default:
    FileHandle.standardError.write(Data("Usage: ReviewPreview [--render DIRECTORY]\n".utf8))
    exit(2)
}
