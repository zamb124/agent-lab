import Foundation

// Receipt and activation are distinct. Seeing a banner must not consume its action.
// Persist only opaque ordering keys. Never persist text, links or ActivityKit tokens.
@available(iOS 16.2, *)
actor TimerLedger {
    static let shared = TimerLedger(directory: .applicationSupportDirectory)

    struct Decision: Sendable {
        let accepted: Bool
        let latest: [String: Int64]

        func obsolete(_ stamp: TimerStamp) -> Bool {
            (latest[stamp.thread] ?? -1) > stamp.version
        }
    }

    private struct Entry: Codable, Equatable {
        let version: Int64
        let claimed: Bool
        let until: Date
    }

    private let directory: URL
    init(directory: URL) {
        self.directory = directory
    }

    func reconcile(seen: [TimerStamp], active: [TimerStamp], claim: TimerStamp? = nil) throws -> Decision {
        try Task.checkCancellation()
        if seen.isEmpty && active.isEmpty && claim == nil { return Decision(accepted: true, latest: [:]) }
        let file = directory.appendingPathComponent("timer-versions.plist")
        let storage = FileManager.default
        let saved: [String: Entry] = storage.fileExists(atPath: file.path)
            ? try PropertyListDecoder().decode([String: Entry].self, from: Data(contentsOf: file)) : [:]
        let now = Date()
        var entries = saved.filter { $0.value.until > now }
        func record(_ stamp: TimerStamp, claimed: Bool) {
            if let old = entries[stamp.thread],
               old.version > stamp.version || (old.version == stamp.version && (old.claimed || !claimed)) { return }
            entries[stamp.thread] = Entry(version: stamp.version, claimed: claimed, until: now.addingTimeInterval(86400))
        }
        for stamp in seen { record(stamp, claimed: false) }
        for stamp in active { record(stamp, claimed: true) }
        var accepted = true
        if let claim {
            let previous = entries[claim.thread]
            accepted = !claim.ended && (previous.map {
                claim.version > $0.version || (claim.version == $0.version && !$0.claimed)
            } ?? true)
            if accepted { record(claim, claimed: true) }
        }
        if entries != saved {
            try storage.createDirectory(at: directory, withIntermediateDirectories: true)
            try PropertyListEncoder().encode(entries).write(to: file, options: .atomic)
        }
        return Decision(accepted: accepted, latest: entries.mapValues { $0.version })
    }
}
