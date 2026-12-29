import AppKit
import Darwin
import Foundation
import Network
import LorybirdProtocol

@MainActor final class LocalRoutes {
    private var listener: NWListener?
    private var routes: [LocalRoute] = []
    private var forwarding: [UInt16: Process] = [:]
    private var dnsMap = [String: String]()
    private var pendingConnections = 0
    private var probe: Process?
    private var opening = false
    private var generation = UUID()
    private let queue = DispatchQueue(label: "local.lorybird.dns")
    var rows: [LocalRoute] { routes.filter { $0.expiresAt > Date() && ($0.mode == "direct" || forwarding[$0.guestPort]?.isRunning == true) } }
    func revokeAll() {
        generation = UUID(); routes.removeAll(); dnsMap.removeAll(); if let probe, probe.isRunning { probe.terminate() }; probe = nil
        forwarding.values.forEach { if $0.isRunning { $0.terminate() } }; forwarding.removeAll()
        listener?.cancel(); listener = nil
    }
    func revoke(port: UInt16) {
        if let process = forwarding.removeValue(forKey: port), process.isRunning { process.terminate() }
        let direct = routes.contains { $0.guestPort == port && $0.mode == "direct" }
        routes.removeAll { $0.guestPort == port || (direct && $0.mode == "direct") }
        if direct { dnsMap.removeAll(); listener?.cancel(); listener = nil }
    }
    private func startDNS() throws {
        if listener != nil { return }
        guard let port = NWEndpoint.Port(rawValue: LocalDNS.port) else { throw WireError.invalid }
        let parameters = NWParameters.udp; parameters.requiredLocalEndpoint = .hostPort(host: .ipv4(.loopback), port: port)
        let server = try NWListener(using: parameters)
        server.newConnectionHandler = { [weak self] connection in
            Task { @MainActor in
                guard let self, self.listener === server, self.pendingConnections < 32 else { connection.cancel(); return }
                self.pendingConnections += 1
                connection.start(queue: self.queue)
                connection.receiveMessage { [weak self] data, _, _, _ in
                    Task { @MainActor in
                        guard let self else { connection.cancel(); return }
                        self.pendingConnections = max(0, self.pendingConnections - 1)
                        guard self.listener === server, let data, let response = LocalDNS.response(data, maps: self.dnsMap) else { connection.cancel(); return }
                        connection.send(content: response, completion: .contentProcessed { _ in connection.cancel() })
                    }
                }
                self.queue.asyncAfter(deadline: .now() + 2) { connection.cancel() }
            }
        }
        server.stateUpdateHandler = { [weak self] state in
            if case .failed = state { Task { @MainActor in if self?.listener === server { self?.listener = nil; self?.dnsMap.removeAll(); self?.routes.removeAll { $0.mode == "direct" } }; server.cancel() } }
        }
        listener = server; server.start(queue: queue)
    }
    private func safePin(_ endpoint: SSHEndpoint, id: UUID) throws -> (String, URL) {
        guard LocalDNS.privateIPv4(endpoint.address) != nil, endpoint.port == 22,
              !endpoint.username.isEmpty, endpoint.username.first != "-", endpoint.username.utf8.count <= 24,
              endpoint.username.utf8.allSatisfy({ (97...122).contains($0) || (48...57).contains($0) || $0 == 45 || $0 == 95 }),
              endpoint.hostPublicKey.hasPrefix("ssh-ed25519 "), !endpoint.hostPublicKey.contains("\n"),
              Data(base64Encoded: String(endpoint.hostPublicKey.dropFirst("ssh-ed25519 ".count))) != nil else { throw WireError.invalid }
        let alias = "lorybird-" + id.uuidString.lowercased()
        let folder = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/Lorybird/SSH", isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        var info = stat()
        guard folder.path == folder.resolvingSymlinksInPath().path, lstat(folder.path, &info) == 0, info.st_uid == geteuid(), info.st_mode & 0o777 == 0o700 else { throw WireError.invalid }
        // Match Python UUID string naming, including case.
        let pin = folder.appendingPathComponent(id.uuidString.lowercased() + ".known_hosts")
        let bytes = Data((alias + " " + endpoint.hostPublicKey + "\n").utf8)
        if FileManager.default.fileExists(atPath: pin.path) {
            guard lstat(pin.path, &info) == 0, info.st_mode & S_IFMT == S_IFREG, info.st_uid == geteuid(), info.st_mode & 0o777 == 0o600, info.st_size < 4096, try Data(contentsOf: pin) == bytes else { throw WireError.invalid }
        } else {
            let fd = open(pin.path, O_CREAT | O_EXCL | O_WRONLY | O_NOFOLLOW, 0o600); guard fd >= 0 else { throw WireError.io }; defer { close(fd) }
            guard bytes.withUnsafeBytes({ write(fd, $0.baseAddress, bytes.count) }) == bytes.count else { throw WireError.io }
        }
        return (alias, pin)
    }
    private func ssh(endpoint: SSHEndpoint, id: UUID, identity: URL) throws -> [String] {
        let (alias, pin) = try safePin(endpoint, id: id)
        var info = stat()
        guard identity.path == identity.resolvingSymlinksInPath().path, lstat(identity.path, &info) == 0, info.st_mode & S_IFMT == S_IFREG, info.st_uid == geteuid(), info.st_mode & 0o077 == 0 else { throw WireError.invalid }
        return ["-F", "/dev/null", "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", "-o", "IdentityAgent=none", "-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=\(pin.path)", "-o", "GlobalKnownHostsFile=/dev/null", "-o", "HostKeyAlias=\(alias)", "-o", "ProxyCommand=none", "-o", "ProxyJump=none", "-o", "ForwardAgent=no", "-o", "ForwardX11=no", "-o", "PermitLocalCommand=no", "-o", "ControlMaster=no", "-o", "ConnectTimeout=3", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=2", "-o", "ExitOnForwardFailure=yes", "-i", identity.path, "-p", "22"]
    }
    private func launch(_ args: [String]) throws -> Process {
        let process = Process(); process.executableURL = URL(fileURLWithPath: "/usr/bin/ssh"); process.arguments = args
        process.standardInput = FileHandle.nullDevice; process.standardOutput = FileHandle.nullDevice; process.standardError = FileHandle.nullDevice
        try process.run(); return process
    }
    private func resolverReady(_ host: String, ip: String) async -> Bool {
        let path = "/etc/resolver/lorybird"
        var info = stat()
        guard lstat(path, &info) == 0, info.st_uid == 0, info.st_mode & S_IFMT == S_IFREG,
              info.st_mode & 0o022 == 0, info.st_size < 4096,
              let content = try? String(contentsOfFile: path, encoding: .utf8),
              content == "domain lorybird\nnameserver 127.0.0.1\nport 53535\ntimeout 1\n" else { return false }
        return await Task.detached(priority: .utility) {
            var head: UnsafeMutablePointer<addrinfo>?
            var hints = addrinfo(); hints.ai_family = AF_INET; hints.ai_socktype = SOCK_STREAM
            guard getaddrinfo(host, nil, &hints, &head) == 0, let head else { return false }
            defer { freeaddrinfo(head) }
            var current: UnsafeMutablePointer<addrinfo>? = head, found = Set<String>()
            while let row = current {
                if let address = row.pointee.ai_addr {
                    var value = [CChar](repeating: 0, count: Int(NI_MAXHOST))
                    if getnameinfo(address, row.pointee.ai_addrlen, &value, socklen_t(value.count), nil, 0, NI_NUMERICHOST) == 0 { found.insert(String(cString: value)) }
                }
                current = row.pointee.ai_next
            }
            return found == [ip]
        }.value
    }
    private func listenerOwned(_ process: Process, port: UInt16) async -> Bool {
        // lsof is an actual per-PID listener check; no broad process list.
        let pid = process.processIdentifier
        return await Task.detached(priority: .utility) {
            let inspect = Process(), pipe = Pipe()
            inspect.executableURL = URL(fileURLWithPath: "/usr/sbin/lsof")
            inspect.arguments = ["-nP", "-a", "-p", String(pid), "-iTCP:\(port)", "-sTCP:LISTEN", "-Fn"]
            inspect.standardOutput = pipe; inspect.standardError = FileHandle.nullDevice
            do { try inspect.run(); let data = pipe.fileHandleForReading.readDataToEndOfFile(); inspect.waitUntilExit()
                return inspect.terminationStatus == 0 && String(decoding: data, as: UTF8.self).split(separator: "\n").contains("n127.0.0.1:\(port)")
            } catch { return false }
        }.value
    }
    func expose(id: UUID, endpoint: SSHEndpoint, port: UInt16, expiry: Date, identity: URL, direct: Bool) async throws -> LocalRoute {
        guard !opening, port > 0, expiry > Date(), rows.count < 8, !rows.contains(where: { $0.guestPort == port }) else { throw WireError.invalid }
        opening = true; defer { opening = false }
        let stamp = generation, common = try ssh(endpoint: endpoint, id: id, identity: identity), target = endpoint.username + "@" + endpoint.address
        // An actual pinned-key/guest-user SSH login must complete before even a
        // DNS name is announced. No network-wide discovery.
        let probe = try launch(common + ["-T", target, "/usr/bin/true"]); self.probe = probe
        defer { if probe.isRunning { probe.terminate() }; self.probe = nil }
        for _ in 0..<30 where probe.isRunning && generation == stamp { try await Task.sleep(nanoseconds: 100_000_000) }
        guard !probe.isRunning, probe.terminationStatus == 0, generation == stamp, expiry > Date() else { if probe.isRunning { probe.terminate() }; throw WireError.invalid }
        let short = String(id.uuidString.prefix(8)).lowercased(), host = short + ".lorybird"
        if direct {
            do {
                try startDNS(); dnsMap[short] = endpoint.address
                if await resolverReady(host, ip: endpoint.address), generation == stamp, expiry > Date() {
                    let route = LocalRoute(instanceID: id, guestPort: port, url: "http://\(host)" + (port == 80 ? "/" : ":\(port)/"), mode: "direct", expiresAt: expiry, serviceVerified: false)
                    routes.append(route); return route
                }
                if !routes.contains(where: { $0.mode == "direct" }) { dnsMap.removeAll(); listener?.cancel(); listener = nil }
            } catch { if !routes.contains(where: { $0.mode == "direct" }) { dnsMap.removeAll(); listener?.cancel(); listener = nil } }
        }
        guard generation == stamp, expiry > Date() else { throw WireError.revoked }
        // SSH's exact bind and ExitOnForwardFailure are the authority; collision
        // simply tries another port. Never bind a wildcard or guest external host.
        for candidate in UInt16(8080)..<UInt16(8084) {
            guard generation == stamp, expiry > Date() else { throw WireError.revoked }
            let process = try launch(common + ["-N", "-T", "-L", "127.0.0.1:\(candidate):127.0.0.1:\(port)", target])
            forwarding[port] = process
            for _ in 0..<10 where process.isRunning && generation == stamp {
                try await Task.sleep(nanoseconds: 200_000_000)
                if await listenerOwned(process, port: candidate), process.isRunning, generation == stamp, expiry > Date() {
                    let route = LocalRoute(instanceID: id, guestPort: port, url: "http://127.0.0.1:\(candidate)/", mode: "loopback SSH", expiresAt: expiry, serviceVerified: false)
                    routes.append(route); return route
                }
            }
            if process.isRunning { process.terminate() }; forwarding.removeValue(forKey: port)
        }
        throw WireError.io
    }
}
