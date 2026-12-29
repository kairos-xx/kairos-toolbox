import Foundation

/// A nonrecursive, single-label, exact per-instance DNS response. No upstream
/// resolver and no wildcard. Only uncompressed standard one-question IN queries.
public enum LocalDNS {
    public static let port: UInt16 = 53535
    public static func label(_ value: String) -> Bool {
        value.utf8.count == 8 && value.utf8.allSatisfy { (48...57).contains($0) || (97...102).contains($0) }
    }
    public static func privateIPv4(_ value: String) -> [UInt8]? {
        let parts = value.split(separator: ".", omittingEmptySubsequences: false)
        let bytes = parts.compactMap { UInt8($0) }
        guard bytes.count == 4, parts.count == 4, zip(parts, bytes).allSatisfy({ String($0.1) == String($0.0) }) else { return nil }
        guard bytes[0] == 10 || bytes[0] == 192 && bytes[1] == 168 || bytes[0] == 172 && (16...31).contains(bytes[1]), bytes[3] != 0, bytes[3] != 255 else { return nil }
        return bytes
    }
    public static func response(_ query: Data, maps: [String: String]) -> Data? {
        let q = Array(query)
        guard (17...512).contains(q.count), q[2] & 0xF8 == 0, q[4] == 0, q[5] == 1, q[6...11].allSatisfy({ $0 == 0 }) else { return nil }
        var cursor = 12, names = [String]()
        while cursor < q.count, q[cursor] != 0 {
            let count = Int(q[cursor]); cursor += 1
            guard (1...63).contains(count), cursor + count < q.count, let name = String(bytes: q[cursor..<(cursor + count)], encoding: .ascii) else { return nil }
            names.append(name.lowercased()); cursor += count
        }
        guard cursor + 5 == q.count, q[cursor] == 0, q[cursor+3] == 0, q[cursor+4] == 1 else { return nil }
        let type = UInt16(q[cursor+1]) << 8 | UInt16(q[cursor+2])
        guard type == 1 || type == 28 else { return nil }
        let ip = names.count == 2 && names[1] == "lorybird" && label(names[0]) ? maps[names[0]].flatMap(privateIPv4) : nil
        let answer = type == 1 && ip != nil
        var result: [UInt8] = [q[0], q[1], 0x84 | (q[2] & 1), ip == nil ? 3 : 0, 0, 1, 0, answer ? 1 : 0, 0, 0, 0, 0]
        result += q[12...]
        if answer, let ip { result += [0xC0, 0x0C, 0, 1, 0, 1, 0, 0, 0, 0, 0, 4] + ip }
        return Data(result)
    }
}
