import ActivityKit
import Capacitor
import CryptoKit
import UIKit
import UserNotifications
import os

// Capacitor retains ownership of registration, foreground presentation and normal taps.
final class PushActions: NSObject, NotificationHandlerProtocol {
    static let track = "LINNEX_TRACK"
    static let openAndTrack = "LINNEX_OPEN_TRACK"

    private let downstream: NotificationHandlerProtocol
    private weak var shell: ShellPlugin?
    private var pending: (deadline: Date, thread: String?)?
    private var observer: Task<Void, Never>?
    private var expiry: Task<Void, Never>?
    private var announcedRegistration: SHA256.Digest?

    init(_ handler: NotificationHandlerProtocol, shell: ShellPlugin) {
        downstream = handler
        self.shell = shell
        super.init()
        NotificationCenter.default.addObserver(self, selector: #selector(resume),
            name: UIApplication.didBecomeActiveNotification, object: nil)
    }

    deinit {
        observer?.cancel()
        expiry?.cancel()
    }

    func willPresent(notification: UNNotification) -> UNNotificationPresentationOptions {
        downstream.willPresent(notification: notification)
    }

    func didReceive(response: UNNotificationResponse) {
        let action = response.actionIdentifier
        if action != Self.track {
            downstream.didReceive(response: response)
        }
        guard action == Self.track || action == Self.openAndTrack else { return }
        let content = response.notification.request.content
        guard content.categoryIdentifier == "LINNEX_TIMER",
              let raw = content.userInfo["countdown"] as? String, let seconds = Int64(raw) else { return }
        DispatchQueue.main.async { [weak self] in
            self?.pending = (Date(timeIntervalSince1970: TimeInterval(seconds)), content.userInfo["timer_thread"] as? String)
            self?.resume()
        }
    }

    private var activeRegistration: (thread: String, token: Data)? {
        guard #available(iOS 16.2, *),
              let timer = Activity<TimerAttributes>.activities.first(where: { $0.activityState == .active }),
              let thread = timer.attributes.thread, let token = timer.pushToken,
              timer.content.state.deadline > Date() else { return nil }
        return (thread, token)
    }

    // Read the current token on demand. Never retain it in WebView storage or in a queued event.
    func registration() -> [String: String] {
        guard let (thread, token) = activeRegistration else { return [:] }
        return ["activity_token": token.map { String(format: "%02x", $0) }.joined(), "timer_thread": thread]
    }

    // The system can end an activity while the observer is suspended. Reconcile on
    // resume too, without re-registering the same activity on every foreground.
    @MainActor private func reconcileRegistration() {
        let current = activeRegistration.map { SHA256.hash(data: Data($0.thread.utf8) + $0.token) }
        guard current != announcedRegistration else { return }
        announcedRegistration = current
        shell?.notifyListeners("timerChanged", data: [:])
    }

    @MainActor func clear() async {
        pending = nil
        announcedRegistration = nil
        observer?.cancel()
        expiry?.cancel()
        if #available(iOS 16.2, *) {
            for timer in Activity<TimerAttributes>.activities {
                await timer.end(nil, dismissalPolicy: .immediate)
            }
        }
    }

    @objc private func resume() {
        guard #available(iOS 16.2, *), UIApplication.shared.applicationState == .active else { return }
        let now = Date()
        let requested = pending.flatMap { $0.deadline > now && $0.deadline.timeIntervalSince(now) <= 8 * 3600 ? $0 : nil }
        pending = nil
        observer?.cancel()
        expiry?.cancel()
        observer = Task { @MainActor [weak self] in
            var current: Activity<TimerAttributes>?
            for timer in Activity<TimerAttributes>.activities {
                guard !Task.isCancelled else { return }
                if timer.content.state.deadline <= now || current != nil ||
                    (requested != nil && requested?.thread != timer.attributes.thread) {
                    await timer.end(nil, dismissalPolicy: .immediate)
                } else {
                    current = timer
                }
            }
            guard !Task.isCancelled else { return }
            if let request = requested, ActivityAuthorizationInfo().areActivitiesEnabled {
                let content = ActivityContent(state: TimerAttributes.ContentState(deadline: request.deadline),
                                              staleDate: request.deadline)
                if let timer = current {
                    if timer.content.state != content.state { await timer.update(content) }
                } else {
                    let attributes = TimerAttributes(started: now, thread: request.thread)
                    do {
                        current = try Activity.request(attributes: attributes, content: content,
                                                       pushType: request.thread == nil ? nil : .token)
                    } catch {
                        Logger().error("Unable to start Live Activity: \(error.localizedDescription, privacy: .private)")
                    }
                }
            }
            guard !Task.isCancelled else { return }
            self?.reconcileRegistration()
            guard let timer = current else { return }
            self?.scheduleEnd(timer)
            await withTaskGroup(of: Void.self) { group in
                if timer.attributes.thread != nil {
                    group.addTask { @MainActor [weak self] in
                        for await _ in timer.pushTokenUpdates {
                            guard !Task.isCancelled else { break }
                            self?.reconcileRegistration()
                        }
                    }
                }
                group.addTask { @MainActor [weak self] in
                    for await _ in timer.contentUpdates {
                        guard !Task.isCancelled else { break }
                        self?.scheduleEnd(timer)
                    }
                }
                for await state in timer.activityStateUpdates {
                    guard !Task.isCancelled else { break }
                    if state == .ended || state == .dismissed {
                        self?.expiry?.cancel()
                        self?.reconcileRegistration()
                        break
                    }
                }
                group.cancelAll()
            }
        }
    }

    @available(iOS 16.2, *)
    private func scheduleEnd(_ timer: Activity<TimerAttributes>) {
        expiry?.cancel()
        let end = timer.content.state.deadline
        expiry = Task {
            do { try await Task.sleep(for: .seconds(max(0, end.timeIntervalSinceNow))) } catch { return }
            guard !Task.isCancelled, timer.content.state.deadline == end else { return }
            await timer.end(nil, dismissalPolicy: .immediate)
        }
    }
}
