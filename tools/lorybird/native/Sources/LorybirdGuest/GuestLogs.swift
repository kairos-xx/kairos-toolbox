import Foundation
import LorybirdProtocol

/// The Apple `log show` executable is invoked with fixed arguments inside the
/// guest. No user-supplied predicate, archive, host log, or privilege elevation.
enum GuestLogs {
    private struct Entry: Decodable {
        let timestamp: String
        let processImagePath: String?
        let subsystem: String?
        let category: String?
        let messageType: String?
        let eventMessage: String?
    }
    static func read(_ request: LogRequest, policy: GuestExecutionPolicy, current: () -> Bool) throws -> LogResult {
        try request.validate()
        let local = try GuestExecutionPolicy(directory: policy.directory, executables: ["/usr/bin/log"], exchange: nil)
        let run = RunRequest(argv: ["/usr/bin/log", "show", "--last", "\(request.minutes)m", "--style", "ndjson", "--no-pager", "--no-debug", "--no-info", "--no-signpost", "--color", "none"], timeoutSeconds: 8)
        let result = try GuestProcess.run(run, policy: local, current: current)
        var rows = [LogRow]()
        for line in result.output.split(separator: "\n") {
            guard let object = try? JSONDecoder().decode(Entry.self, from: Data(line.utf8)) else { continue }
            let stamp = object.timestamp
            // Return metadata by default; message text is opt-in, redacted and bounded.
            let process = object.processImagePath.map { URL(fileURLWithPath: $0).lastPathComponent }
            let message = request.includeMessage ? object.eventMessage.map(redact) : nil
            rows.append(LogRow(timestamp: String(stamp.prefix(80)), process: process.map { String($0.prefix(80)) }, subsystem: object.subsystem.map { String($0.prefix(120)) }, category: object.category.map { String($0.prefix(120)) }, level: object.messageType.map { String($0.prefix(40)) }, message: message))
            if rows.count > request.limit { rows.removeFirst() }
        }
        let complete = result.exitCode == 0 && !result.timedOut && !result.cancelled && !result.truncated
        return LogResult(scope: complete ? "Guest unified log (system permission applied; message text omitted unless explicitly requested)" : "Guest log incomplete, denied or truncated; not a verified tail", complete: complete, entries: rows)
    }
    private static func redact(_ message: String) -> String {
        var output = message
        for pattern in [#"(?i)(password|passwd|secret|token|authorization|api[_-]?key)\s*[:=]\s*[^\s,;]+"#, #"(?i)bearer\s+[A-Za-z0-9._~+/-]+"#, #"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"#, #"/Users/[^/\s]+"#] {
            output = output.replacingOccurrences(of: pattern, with: "[redacted]", options: .regularExpression)
        }
        return String(output.prefix(256))
    }
}
