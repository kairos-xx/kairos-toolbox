import Foundation
import Darwin
import LorybirdProtocol

/// The policy exists only in the foreground guest helper. The host cannot
/// alter it, and every executable is independently chosen inside the VM.
struct GuestExecutionPolicy {
    let directory: URL
    let allowedExecutables: Set<String>
    let exchange: URL?
    let maxCopyBytes: UInt64
    let maxCopyEntries: Int
    let maxCopySeconds: Int
    let allowPull: Bool
    let allowLogs: Bool
    let sshUser: String?
    init(directory: URL, executables: [String], exchange: URL?, maxCopyMiB: Int = 512, maxCopyEntries: Int = 2048, maxCopySeconds: Int = 120, allowPull: Bool = false, allowLogs: Bool = false, sshUser: String? = nil) throws {
        self.allowPull = allowPull; self.allowLogs = allowLogs
        if let sshUser { guard !sshUser.isEmpty, sshUser.utf8.count <= 24, sshUser.utf8.allSatisfy({ (97...122).contains($0) || (48...57).contains($0) || $0 == 45 || $0 == 95 }) else { throw WireError.invalid } }; self.sshUser = sshUser
        guard (16...16384).contains(maxCopyMiB), (1...20000).contains(maxCopyEntries), (1...600).contains(maxCopySeconds) else { throw WireError.invalid }
        self.maxCopyBytes = UInt64(maxCopyMiB) * 1024 * 1024; self.maxCopyEntries = maxCopyEntries; self.maxCopySeconds = maxCopySeconds
        let resolved = directory.standardizedFileURL.resolvingSymlinksInPath()
        guard resolved.path == directory.standardizedFileURL.path,
              resolved.path != "/", (try resolved.resourceValues(forKeys: [.isDirectoryKey])).isDirectory == true else { throw WireError.invalid }
        self.directory = resolved
        if let exchange {
            let mount = exchange.standardizedFileURL.resolvingSymlinksInPath()
            guard mount.path == exchange.standardizedFileURL.path, mount.lastPathComponent == "Exchange", (try mount.resourceValues(forKeys: [.isDirectoryKey])).isDirectory == true else { throw WireError.invalid }
            self.exchange = mount
        } else { self.exchange = nil }
        var approved = Set<String>()
        let prohibited: Set<String> = ["sh", "bash", "zsh", "fish", "csh", "tcsh", "ksh", "env", "osascript", "sudo", "su", "launchctl", "ssh", "nohup"]
        for path in executables {
            let requested = URL(fileURLWithPath: path)
            let executable = requested.standardizedFileURL.resolvingSymlinksInPath()
            guard path.hasPrefix("/"), !prohibited.contains(executable.lastPathComponent), !prohibited.contains(requested.lastPathComponent),
                  FileManager.default.isExecutableFile(atPath: executable.path),
                  (try executable.resourceValues(forKeys: [.isRegularFileKey])).isRegularFile == true else { throw WireError.invalid }
            approved.insert(executable.path)
        }
        allowedExecutables = approved
    }
    func executable(for request: RunRequest) throws -> String {
        try request.validate()
        guard let first = request.argv.first else { throw WireError.invalid }
        let path = URL(fileURLWithPath: first).standardizedFileURL.resolvingSymlinksInPath().path
        guard allowedExecutables.contains(path) else { throw WireError.invalid }
        return path
    }
}

enum GuestProcess {
    private static let outputCap = 1_048_576
    /// Spawn direct argv (never a shell), close stdin, merge bounded output, use
    /// a dedicated process group, terminate it on completion, revoke or timeout.
    /// A determined allowed program can escape a process group; do not approve
    /// untrusted executables. The guest account and VM remain the security boundary.
    static func run(_ request: RunRequest, policy: GuestExecutionPolicy, current: () -> Bool) throws -> ProcessResult {
        let executable = try policy.executable(for: request)
        guard current() else { throw WireError.revoked }
        let cwd = open(policy.directory.path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW)
        guard cwd >= 0 else { throw WireError.io }; defer { close(cwd) }
        var fds = [Int32](repeating: -1, count: 2)
        guard pipe(&fds) == 0 else { throw WireError.io }
        let input = fds[0], output = fds[1]
        defer { close(input) }
        var outputOpen = true; defer { if outputOpen { close(output) } }
        var actions: posix_spawn_file_actions_t?, attributes: posix_spawnattr_t?
        guard posix_spawn_file_actions_init(&actions) == 0 else { throw WireError.io }
        defer { posix_spawn_file_actions_destroy(&actions) }
        guard posix_spawnattr_init(&attributes) == 0 else { throw WireError.io }
        defer { posix_spawnattr_destroy(&attributes) }
        let chdirResult: Int32
        if #available(macOS 26, *) { chdirResult = posix_spawn_file_actions_addfchdir(&actions, cwd) }
        else { chdirResult = posix_spawn_file_actions_addfchdir_np(&actions, cwd) }
        guard chdirResult == 0,
              posix_spawn_file_actions_addopen(&actions, STDIN_FILENO, "/dev/null", O_RDONLY, 0) == 0,
              posix_spawn_file_actions_adddup2(&actions, output, STDOUT_FILENO) == 0,
              posix_spawn_file_actions_adddup2(&actions, output, STDERR_FILENO) == 0,
              posix_spawn_file_actions_addclose(&actions, input) == 0,
              posix_spawn_file_actions_addclose(&actions, output) == 0,
              posix_spawn_file_actions_addclose(&actions, cwd) == 0,
              posix_spawnattr_setpgroup(&attributes, 0) == 0,
              posix_spawnattr_setflags(&attributes, Int16(POSIX_SPAWN_SETPGROUP)) == 0,
              fcntl(input, F_SETFL, O_NONBLOCK) == 0 else { throw WireError.io }
        let environment = ["PATH=/usr/bin:/bin:/usr/sbin:/sbin", "HOME=\(FileManager.default.homeDirectoryForCurrentUser.path)", "LANG=en_US.UTF-8"]
        var argv = ([executable] + Array(request.argv.dropFirst())).map { strdup($0) }
        var envp = environment.map { strdup($0) }
        defer { for pointer in argv + envp { free(pointer) } }
        guard argv.allSatisfy({ $0 != nil }), envp.allSatisfy({ $0 != nil }) else { throw WireError.io }
        argv.append(nil); envp.append(nil)
        var pid: pid_t = 0
        guard posix_spawn(&pid, executable, &actions, &attributes, &argv, &envp) == 0, pid > 0 else { throw WireError.io }
        close(output); outputOpen = false
        var reaped = false
        defer { if !reaped { _ = kill(-pid, SIGKILL); var status: Int32 = 0; _ = waitpid(pid, &status, 0) } }
        var data = Data(), buffer = [UInt8](repeating: 0, count: 8192)
        var timedOut = false, cancelled = false, truncated = false
        let deadline = Date().addingTimeInterval(Double(request.timeoutSeconds))
        while true {
            guard current() else { cancelled = true; break }
            guard Date() < deadline else { timedOut = true; break }
            let count = buffer.withUnsafeMutableBytes { read(input, $0.baseAddress, $0.count) }
            if count > 0 {
                let left = outputCap - data.count
                data.append(contentsOf: buffer.prefix(min(left, count)))
                if count > left { truncated = true; break }
            } else if count < 0 && errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR { throw WireError.io }
            // WNOWAIT leaves our leader unreaped: its PID/PGID cannot be recycled
            // before the process-group kill below.
            var info = siginfo_t()
            guard waitid(P_PID, id_t(pid), &info, WEXITED | WNOHANG | WNOWAIT) == 0 else { if errno == EINTR { continue }; throw WireError.io }
            if info.si_pid == pid {
                _ = kill(-pid, SIGKILL) // Terminate remaining group members before reaping.
                while data.count < outputCap {
                    let remaining = outputCap - data.count
                    let n = buffer.withUnsafeMutableBytes { read(input, $0.baseAddress, min($0.count, remaining)) }
                    if n <= 0 { break }; data.append(contentsOf: buffer.prefix(n))
                }
                let code = info.si_code == CLD_EXITED ? info.si_status : -info.si_status
                var status: Int32 = 0; guard waitpid(pid, &status, 0) == pid else { throw WireError.io }; reaped = true
                return ProcessResult(exitCode: code, timedOut: false, cancelled: false, truncated: data.count >= outputCap, output: String(decoding: data, as: UTF8.self))
            }
            if count <= 0 { Thread.sleep(forTimeInterval: 0.02) }
        }
        _ = kill(-pid, SIGKILL); var status: Int32 = 0
        guard waitpid(pid, &status, 0) == pid else { throw WireError.io }; reaped = true
        return ProcessResult(exitCode: nil, timedOut: timedOut, cancelled: cancelled, truncated: truncated, output: String(decoding: data, as: UTF8.self))
    }
}
