import XCTest
@testable import LorybirdProtocol

final class MenuVMStateTests: XCTestCase {
    func testStatePriorityAndNonColorLabels() {
        XCTAssertEqual(MenuVMState.resolve(phase: "Ready", running: false, busy: false, paused: false), .stopped)
        XCTAssertEqual(MenuVMState.resolve(phase: "Running", running: true, busy: false, paused: false), .running)
        XCTAssertEqual(MenuVMState.resolve(phase: "Paused", running: false, busy: false, paused: true), .paused)
        XCTAssertEqual(MenuVMState.resolve(phase: "Installing", running: false, busy: true, paused: false), .working)
        XCTAssertEqual(MenuVMState.resolve(phase: "Stopped with error", running: false, busy: false, paused: false), .failed)
        XCTAssertEqual(MenuVMState.resolve(phase: "Shutting down", running: true, busy: true, paused: false), .working)
    }
}

extension MenuVMStateTests {
    func testDockFollowsVisibleWindowsAndModalPresentation() {
        XCTAssertTrue(WindowPresentation.regular(visibleWindows: 1, modalDepth: 0, hidden: false))
        XCTAssertTrue(WindowPresentation.regular(visibleWindows: 2, modalDepth: 1, hidden: false))
        XCTAssertTrue(WindowPresentation.regular(visibleWindows: 0, modalDepth: 1, hidden: false))
        XCTAssertFalse(WindowPresentation.regular(visibleWindows: 0, modalDepth: 0, hidden: false))
        XCTAssertFalse(WindowPresentation.regular(visibleWindows: 2, modalDepth: 0, hidden: true))
    }
    func testRealRatiosAndUnknownCounters() {
        XCTAssertEqual(MenuUtilization.cpu(previous: [1, 2, 3, 4], current: [3, 4, 8, 5]), 0.5)
        XCTAssertNil(MenuUtilization.cpu(previous: [1, 2, 3, 4], current: [0, 4, 8, 5]))
        XCTAssertNil(MenuUtilization.cpu(previous: [1, 2, 3, 4], current: [1, 2, 3, 4]))
        XCTAssertNil(MenuUtilization.cpu(previous: nil, current: [1, 2, 3, 4]))
        XCTAssertEqual(MenuUtilization.disk(capacity: 100, available: 30), 0.7)
        XCTAssertNil(MenuUtilization.disk(capacity: 100, available: 101))
        XCTAssertNil(MenuUtilization.fraction(used: 0, total: 0))
    }
}
