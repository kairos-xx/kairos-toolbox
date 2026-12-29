import Foundation
import XCTest
@testable import LorybirdProtocol

final class LocalDNSTests: XCTestCase {
    private func query(_ names: [String], type: UInt8 = 1) -> Data {
        var res: [UInt8] = [0x12, 0x34, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0]
        for name in names { res.append(UInt8(name.utf8.count)); res += name.utf8 }
        res += [0, 0, type, 0, 1]; return Data(res)
    }
    func testExactLeaseNameAndNoWildcard() throws {
        let map = ["a7c92f10": "192.168.64.5"]
        let result = try XCTUnwrap(LocalDNS.response(query(["a7c92f10", "lorybird"]), maps: map))
        XCTAssertEqual(Array(result.suffix(4)), [192, 168, 64, 5])
        XCTAssertEqual(result[7], 1)
        XCTAssertEqual(result[3], 0)
        XCTAssertEqual(LocalDNS.response(query(["b7c92f10", "lorybird"]), maps: map)?[3], 3)
        XCTAssertEqual(LocalDNS.response(query(["a7c92f10", "example", "com"]), maps: map)?[3], 3)
        XCTAssertEqual(LocalDNS.response(query(["a7c92f10", "lorybird"], type: 28), maps: map)?[7], 0)
        XCTAssertEqual(LocalDNS.response(query(["a7c92f10", "lorybird"]), maps: [:])?[3], 3)
        XCTAssertNil(LocalDNS.response(query(["a7c92f10", "lorybird"], type: 16), maps: map))
        XCTAssertNil(LocalDNS.privateIPv4("127.0.0.1"))
        XCTAssertNil(LocalDNS.privateIPv4("169.254.169.254"))
        XCTAssertNil(LocalDNS.privateIPv4("1.2.3.4"))
        XCTAssertNil(LocalDNS.privateIPv4("192.168.64.255"))
    }
}
