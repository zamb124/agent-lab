import AppIntents
import ActivityKit
import Foundation

// Never put the notification, recipient or destination on a persistent public surface.
@available(iOS 16.2, *)
struct TimerAttributes: ActivityAttributes {
    struct ContentState: Codable, Hashable {
        let deadlineUnix: Int64
        var deadline: Date { Date(timeIntervalSince1970: TimeInterval(deadlineUnix)) }
        init(deadline: Date) { deadlineUnix = Int64(deadline.timeIntervalSince1970) }
    }
    let started: Date
    let thread: String?
}

@available(iOS 17, *)
struct StopTimer: LiveActivityIntent {
    static var title: LocalizedStringResource = "Stop timer"
    @Parameter(title: "Timer") var timerID: String
    init() {}
    init(_ id: String) { timerID = id }

    func perform() async throws -> some IntentResult {
        if let timer = Activity<TimerAttributes>.activities.first(where: { $0.id == timerID }) {
            await timer.end(nil, dismissalPolicy: .immediate)
        }
        return .result()
    }
}
