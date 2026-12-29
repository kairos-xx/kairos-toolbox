import Darwin
import XCTest

final class DetachedFinalizerTests: XCTestCase {
    /// A synthetic inert process validates the same native spawn/session/fd constraints; no GUI or OS shutdown occurs.
    func testDetachedProcessOwnsSessionAndHasNoTerminalDescriptors() throws {
        var actions: posix_spawn_file_actions_t?, attributes: posix_spawnattr_t?
        XCTAssertEqual(posix_spawn_file_actions_init(&actions), 0)
        defer { posix_spawn_file_actions_destroy(&actions) }
        XCTAssertEqual(posix_spawnattr_init(&attributes), 0)
        defer { posix_spawnattr_destroy(&attributes) }
        XCTAssertEqual(posix_spawnattr_setflags(&attributes, Int16(POSIX_SPAWN_SETSID | POSIX_SPAWN_CLOEXEC_DEFAULT)), 0)
        XCTAssertEqual(posix_spawn_file_actions_addopen(&actions, STDIN_FILENO, "/dev/null", O_RDONLY, 0), 0)
        XCTAssertEqual(posix_spawn_file_actions_addopen(&actions, STDOUT_FILENO, "/dev/null", O_WRONLY, 0), 0)
        XCTAssertEqual(posix_spawn_file_actions_addopen(&actions, STDERR_FILENO, "/dev/null", O_WRONLY, 0), 0)
        // Use the system Python solely as a fixed local inert test fixture, never production guest command execution.
        let arguments: [String] = ["/usr/bin/python3", "-I", "-c", "import os; assert os.getsid(0) == os.getpid(); assert not any(os.isatty(i) for i in (0,1,2))"]
        let environment: [String] = ["PATH=/usr/bin:/bin", "LANG=en_US.UTF-8"]
        var argv = arguments.map { strdup($0) }; var envp = environment.map { strdup($0) }
        defer { for pointer in argv + envp { free(pointer) } }
        argv.append(nil); envp.append(nil)
        var pid: pid_t = 0
        XCTAssertEqual(posix_spawn(&pid, arguments[0], &actions, &attributes, &argv, &envp), 0)
        XCTAssertGreaterThan(pid, 0)
        var status: Int32 = -1
        XCTAssertEqual(waitpid(pid, &status, 0), pid)
        XCTAssertEqual(status, 0)
    }
}
