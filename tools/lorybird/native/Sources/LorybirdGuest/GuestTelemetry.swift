import Foundation
import Darwin
import LorybirdProtocol

/// Only callable by an authorized helper inside the VM. Never collects process
/// argv, environments, window titles, clipboard, or host process information.
enum GuestTelemetry {
    static func sample() -> GuestMetrics {
        let guest = ProcessInfo.processInfo, host = mach_host_self()
        defer { mach_port_deallocate(mach_task_self_, host) }
        var cpu = host_cpu_load_info(), cpuCount = mach_msg_type_number_t(MemoryLayout<host_cpu_load_info>.size / MemoryLayout<integer_t>.size)
        let cpuStatus = withUnsafeMutablePointer(to: &cpu) { pointer in pointer.withMemoryRebound(to: integer_t.self, capacity: Int(cpuCount)) { host_statistics(host, HOST_CPU_LOAD_INFO, $0, &cpuCount) } }
        let ticks: [UInt32]? = cpuStatus == KERN_SUCCESS ? [cpu.cpu_ticks.0, cpu.cpu_ticks.1, cpu.cpu_ticks.2, cpu.cpu_ticks.3] : nil
        var memory = vm_statistics64(), count = mach_msg_type_number_t(MemoryLayout<vm_statistics64>.size / MemoryLayout<integer_t>.size), page: vm_size_t = 0
        let pageStatus = host_page_size(host, &page)
        let memoryStatus = withUnsafeMutablePointer(to: &memory) { pointer in pointer.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { host_statistics64(host, HOST_VM_INFO64, $0, &count) } }
        let memoryOK = memoryStatus == KERN_SUCCESS && pageStatus == KERN_SUCCESS
        let capacity = try? URL(fileURLWithPath: "/").resourceValues(forKeys: [.volumeTotalCapacityKey, .volumeAvailableCapacityKey])
        // Bound list allocation; active and exiting processes are observations,
        // not an assumption of stable identities across subsequent samples.
        let reported = proc_listallpids(nil, 0), limit = max(0, min(reported + 32, 1024))
        var pids = [pid_t](repeating: 0, count: Int(limit))
        let actual = pids.withUnsafeMutableBytes { raw in proc_listallpids(raw.baseAddress, Int32(raw.count)) }
        var rows = [GuestProcessMetrics]()
        for pid in pids.prefix(max(0, min(Int(actual), pids.count))).filter({ $0 > 0 }).sorted() {
            var name = [CChar](repeating: 0, count: 256), task = proc_taskinfo()
            let nameCount = name.withUnsafeMutableBytes { raw in proc_name(pid, raw.baseAddress, UInt32(raw.count)) }
            let processName = nameCount > 0 ? name.withUnsafeBufferPointer { ptr in ptr.baseAddress.flatMap { String(validatingUTF8: $0) } } : nil
            let size = Int32(MemoryLayout<proc_taskinfo>.size)
            let returned = proc_pidinfo(pid, PROC_PIDTASKINFO, 0, &task, size)
            rows.append(GuestProcessMetrics(pid: pid, name: processName, residentBytes: returned == size ? task.pti_resident_size : nil, userTimeRaw: returned == size ? task.pti_total_user : nil, systemTimeRaw: returned == size ? task.pti_total_system : nil))
        }
        return GuestMetrics(scope: "guest OS only; CPU ticks [user, system, idle, nice] and process CPU cumulative native counters; missing values unavailable; no argv", sampledAt: Date(), logicalCPU: guest.activeProcessorCount, cpuTicks: ticks, physicalMemoryBytes: guest.physicalMemory, freeMemoryBytes: memoryOK ? UInt64(memory.free_count) * UInt64(page) : nil, activeMemoryBytes: memoryOK ? UInt64(memory.active_count) * UInt64(page) : nil, inactiveMemoryBytes: memoryOK ? UInt64(memory.inactive_count) * UInt64(page) : nil, guestRootCapacityBytes: capacity?.volumeTotalCapacity.map(Int64.init), guestRootAvailableBytes: capacity?.volumeAvailableCapacity.map(Int64.init), processes: rows, processCountTruncated: reported < 0 || reported > limit || actual >= limit, uptimeSeconds: guest.systemUptime)
    }
}
