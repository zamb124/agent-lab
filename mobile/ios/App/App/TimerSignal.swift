import Foundation

// The server scopes a thread by recipient, company, service and timer.
// The low bit closes the revision. Versions are not timestamps.
struct TimerStamp: Equatable, Sendable {
    let thread: String
    let version: Int64
    var ended: Bool { version & 1 == 1 }

    init?(_ thread: String?, _ version: Int64?) {
        guard let thread, thread.utf8.count == 64,
              thread.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }),
              let version, (0...999_999_999_999_999_999).contains(version) else { return nil }
        self.thread = thread
        self.version = version
    }
}

struct TimerSignal: Sendable {
    let stamp: TimerStamp?
    let deadline: Int64?

    init?(_ data: [AnyHashable: Any]) {
        let scoped = data["timer_thread"] != nil || data["timer_version"] != nil || data["timer_end"] != nil
        if scoped {
            guard let raw = data["timer_version"] as? String,
                  let stamp = TimerStamp(data["timer_thread"] as? String, Int64(raw)),
                  String(stamp.version) == raw else { return nil }
            self.stamp = stamp
            if stamp.ended {
                guard data["timer_end"] as? String == "1", data["countdown"] == nil else { return nil }
                deadline = nil
                return
            }
            guard data["timer_end"] == nil else { return nil }
        } else {
            stamp = nil
        }
        guard let raw = data["countdown"] as? String, raw.utf8.count <= 11,
              let seconds = Int64(raw), seconds > 0, String(seconds) == raw else { return nil }
        deadline = seconds
    }
}
