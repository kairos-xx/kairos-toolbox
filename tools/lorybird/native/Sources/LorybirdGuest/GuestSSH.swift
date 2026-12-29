import Foundation
import Darwin
import LorybirdProtocol

/// Reports only the explicitly authorized guest account, a single private en0
/// address and its actual public SSH host key. No network scanning or passwords.
enum GuestSSH {
    static func endpoint(username: String) throws -> SSHEndpoint {
        var interfaces: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&interfaces) == 0, let head = interfaces else { throw WireError.io }
        defer { freeifaddrs(head) }
        var pointer: UnsafeMutablePointer<ifaddrs>? = head, choices = Set<String>()
        while let current = pointer {
            let item = current.pointee; pointer = item.ifa_next
            guard let name = item.ifa_name, String(cString: name) == "en0", let address = item.ifa_addr, address.pointee.sa_family == UInt8(AF_INET) else { continue }
            var host = [CChar](repeating: 0, count: Int(NI_MAXHOST))
            let status = host.withUnsafeMutableBufferPointer { getnameinfo(address, socklen_t(address.pointee.sa_len), $0.baseAddress, socklen_t($0.count), nil, 0, NI_NUMERICHOST) }
            guard status == 0 else { continue }
            let ip = String(cString: host), bytes = ip.split(separator: ".").compactMap { Int($0) }
            guard bytes.count == 4, bytes.allSatisfy({ (0...255).contains($0) }) else { continue }
            if bytes[0] == 10 || bytes[0] == 192 && bytes[1] == 168 || bytes[0] == 172 && (16...31).contains(bytes[1]) { choices.insert(ip) }
        }
        guard choices.count == 1, let address = choices.first else { throw NSError(domain: "Lorybird guest SSH", code: 1, userInfo: [NSLocalizedDescriptionKey: "Enable owner-approved guest NAT and verify a single private en0 IPv4 address"]) }
        let key = try Bridge.read(URL(fileURLWithPath: "/etc/ssh/ssh_host_ed25519_key.pub"), max: 4096)
        guard let text = String(data: key, encoding: .utf8), let parts = text.split(whereSeparator: { $0.isWhitespace }).first.map(String.init), parts == "ssh-ed25519" else { throw WireError.invalid }
        let tokens = text.split(whereSeparator: { $0.isWhitespace }); guard tokens.count >= 2, Data(base64Encoded: String(tokens[1])) != nil else { throw WireError.invalid }
        // Check the guest loopback listener only; the actual SSH handshake and
        // authentication still occur in the explicitly requested client.
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else { throw WireError.io }; defer { close(fd) }
        var loop = sockaddr_in(); loop.sin_len = UInt8(MemoryLayout<sockaddr_in>.size); loop.sin_family = sa_family_t(AF_INET); loop.sin_port = UInt16(22).bigEndian; loop.sin_addr = in_addr(s_addr: inet_addr("127.0.0.1"))
        guard fcntl(fd, F_SETFL, O_NONBLOCK) == 0 else { throw WireError.io }
        let connected = withUnsafePointer(to: &loop) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { connect(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) } }
        var pending = pollfd(fd: fd, events: Int16(POLLOUT), revents: 0), socketError: Int32 = -1
        var errorSize = socklen_t(MemoryLayout<Int32>.size)
        let ready = connected == 0 || (errno == EINPROGRESS && poll(&pending, 1, 300) > 0 && getsockopt(fd, SOL_SOCKET, SO_ERROR, &socketError, &errorSize) == 0 && socketError == 0)
        guard ready else { throw NSError(domain: "Lorybird guest SSH", code: 2, userInfo: [NSLocalizedDescriptionKey: "Enable Remote Login for the approved guest account in guest System Settings > General > Sharing"]) }
        return SSHEndpoint(address: address, port: 22, username: username, hostPublicKey: "ssh-ed25519 \(tokens[1])")
    }
}
