import Foundation

// Compiled with the shipping ActivityKit model and the app's real persistent ledger.
@main
struct CheckTimer {
    struct ActivityPacket: Decodable {
        struct Content: Decodable {
            let event: String
            let state: TimerAttributes.ContentState
            enum CodingKeys: String, CodingKey { case event, state = "content-state" }
        }
        let aps: Content
    }

    static func main() async throws {
        let folder = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
        let ledger = TimerLedger(directory: folder)
        func bytes(_ name: String) throws -> Data {
            try Data(contentsOf: folder.appendingPathComponent(name + ".json"))
        }
        func signal(_ name: String) throws -> TimerSignal {
            let info = try JSONSerialization.jsonObject(with: bytes(name)) as! [String: Any]
            return TimerSignal(info)!
        }
        let first = try signal("start")
        let moved = try signal("move")
        let end = try signal("cancel")
        let newer = try signal("newer")
        let start = first.stamp!, update = moved.stamp!, cancel = end.stamp!
        precondition(start.thread == update.thread && update.thread == cancel.thread)
        precondition(start.version + 2 == update.version && update.version + 1 == cancel.version)
        precondition(cancel.ended && end.deadline == nil)
        let decoder = JSONDecoder()
        let change = try decoder.decode(ActivityPacket.self, from: bytes("activity-move")).aps
        let stop = try decoder.decode(ActivityPacket.self, from: bytes("activity-cancel")).aps
        precondition(change.event == "update" && change.state.timerVersion == update.version)
        precondition(change.state.deadlineUnix == moved.deadline && change.state.deadlineUnix != first.deadline)
        precondition(stop.event == "end" && stop.state.timerVersion == cancel.version)
        let phase = CommandLine.arguments[2]
        if phase == "start" {
            var info = try JSONSerialization.jsonObject(with: bytes("start")) as! [String: Any]
            info["timer_version"] = "0" + String(start.version)
            precondition(TimerSignal(info) == nil)
            info.removeValue(forKey: "timer_version")
            precondition(TimerSignal(info) == nil)
            info["timer_version"] = String(cancel.version)
            precondition(TimerSignal(info) == nil)
            info["timer_end"] = "1"
            precondition(TimerSignal(info) == nil)
            let anonymous = TimerSignal(["countdown": "1234567890"])
            precondition(anonymous?.deadline == 1234567890 && anonymous?.stamp == nil)
            for invalid in ["NaN", "1.0", "12e3", "+1", "00", "0", "-1", "123456789012"] {
                precondition(TimerSignal(["countdown": invalid]) == nil)
            }
            let observed = try await ledger.reconcile(seen: [start], active: [], claim: start)
            precondition(observed.accepted)
            let active = try await ledger.reconcile(seen: [start], active: [update], claim: start)
            precondition(!active.accepted && active.latest[start.thread] == update.version && active.obsolete(start))
            let closed = try await ledger.reconcile(seen: [cancel, start], active: [update], claim: update)
            precondition(!closed.accepted && closed.latest[start.thread] == cancel.version && !closed.obsolete(newer.stamp!))
            print("OK iOS: server packets, ActivityKit state, +1us, active update, cancellation, malformed input")
        } else {
            precondition(phase == "restart")
            let stale = try await ledger.reconcile(seen: [start], active: [], claim: update)
            precondition(!stale.accepted && stale.latest[start.thread] == cancel.version && stale.obsolete(update))
            for scope in ["recipient", "company", "service"] {
                let other = try signal(scope).stamp!
                let result = try await ledger.reconcile(seen: [], active: [], claim: other)
                precondition(result.accepted && other.thread != start.thread)
            }
            let next = newer.stamp!
            precondition(next.version == cancel.version + 1)
            let wins = try await withThrowingTaskGroup(of: Bool.self) { group in
                for _ in 0..<8 {
                    group.addTask { try await ledger.reconcile(seen: [cancel], active: [], claim: next).accepted }
                }
                var count = 0
                for try await accepted in group where accepted { count += 1 }
                return count
            }
            precondition(wins == 1)
            let file = folder.appendingPathComponent("timer-versions.plist")
            let broken = Data("invalid".utf8)
            try broken.write(to: file)
            do {
                _ = try await ledger.reconcile(seen: [], active: [], claim: start)
                preconditionFailure("Corruption must not reset the ledger")
            } catch is DecodingError {
                let saved = try Data(contentsOf: file)
                precondition(saved == broken)
            }
            print("OK iOS: corrupt journal rejected without overwrite")
            print("OK iOS: second process, delayed move rejected, scopes isolated, new revision 1/8")
        }
    }
}
