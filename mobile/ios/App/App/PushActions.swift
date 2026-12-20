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
    private var pending: TimerSignal?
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
        if #available(iOS 16.2, *), let stamp = TimerSignal(notification.request.content.userInfo)?.stamp {
            Task { @MainActor [weak self] in
                do {
                    let result = try await TimerLedger.shared.reconcile(seen: [stamp], active: [])
                    if stamp.ended && !result.obsolete(stamp) {
                        for timer in Activity<TimerAttributes>.activities where timer.attributes.thread == stamp.thread {
                            if let version = timer.content.state.timerVersion, version > stamp.version { continue }
                            await timer.end(nil, dismissalPolicy: .immediate)
                        }
                        self?.reconcileRegistration()
                    }
                } catch { Logger().error("Unable to record notification revision") }
            }
        }
        return downstream.willPresent(notification: notification)
    }

    func didReceive(response: UNNotificationResponse) {
        let action = response.actionIdentifier
        if action != Self.track {
            downstream.didReceive(response: response)
        }
        guard action == Self.track || action == Self.openAndTrack else { return }
        let content = response.notification.request.content
        guard content.categoryIdentifier == "LINNEX_TIMER",
              let signal = TimerSignal(content.userInfo), signal.deadline != nil else { return }
        DispatchQueue.main.async { [weak self] in
            self?.pending = signal
            self?.resume()
        }
    }

    private var activeRegistration: (thread: String, token: Data)? {
        guard #available(iOS 16.2, *),
              let timer = Activity<TimerAttributes>.activities.first(where: { $0.activityState == .active }),
              let thread = timer.attributes.thread, let token = timer.pushToken,
              let stamp = TimerStamp(thread, timer.content.state.timerVersion), !stamp.ended,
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
        observer?.cancel()
        expiry?.cancel()
        observer = Task { @MainActor [weak self] in
            let center = UNUserNotificationCenter.current()
            let delivered = await center.deliveredNotifications()
            guard !Task.isCancelled else { return }
            let banners = delivered.compactMap { item -> (String, TimerStamp)? in
                guard let stamp = TimerSignal(item.request.content.userInfo)?.stamp else { return nil }
                return (item.request.identifier, stamp)
            }
            let activities = Activity<TimerAttributes>.activities
            let active = activities.compactMap { TimerStamp($0.attributes.thread, $0.content.state.timerVersion) }
            let now = Date()
            var requested = self?.pending.flatMap { signal -> TimerSignal? in
                guard let seconds = signal.deadline, ActivityAuthorizationInfo().areActivitiesEnabled else { return nil }
                let left = Date(timeIntervalSince1970: TimeInterval(seconds)).timeIntervalSince(now)
                return left > 0 && left <= 8 * 3600 ? signal : nil
            }
            let result: TimerLedger.Decision
            do {
                result = try await TimerLedger.shared.reconcile(
                    seen: banners.map { $0.1 }, active: active, claim: requested?.stamp)
            } catch {
                if !Task.isCancelled { Logger().error("Unable to verify timer revision") }
                return
            }
            guard !Task.isCancelled else { return }
            self?.pending = nil
            if !result.accepted { requested = nil }
            let obsolete = banners.compactMap { id, stamp in result.obsolete(stamp) ? id : nil }
            if !obsolete.isEmpty { center.removeDeliveredNotifications(withIdentifiers: obsolete) }

            var current: Activity<TimerAttributes>?
            for timer in activities {
                guard !Task.isCancelled else { return }
                let thread = timer.attributes.thread
                let stamp = TimerStamp(thread, timer.content.state.timerVersion)
                // ActivityKit may have advanced while the journal write was suspended.
                if let stamp, let claim = requested?.stamp, stamp.thread == claim.thread,
                   stamp.version >= claim.version { requested = nil }
                let replacing = requested?.stamp?.thread == thread && requested != nil
                let valid = thread == nil || stamp.map { !$0.ended && (!result.obsolete($0) || replacing) } == true
                if !valid || timer.content.state.deadline <= now || current != nil ||
                    (requested != nil && !replacing) {
                    await timer.end(nil, dismissalPolicy: .immediate)
                } else {
                    current = timer
                }
            }
            guard !Task.isCancelled else { return }
            if let request = requested, let seconds = request.deadline {
                let state = TimerAttributes.ContentState(deadlineUnix: seconds, timerVersion: request.stamp?.version)
                let content = ActivityContent(state: state, staleDate: state.deadline)
                if let timer = current {
                    if timer.content.state != state,
                       (timer.content.state.timerVersion ?? -1) <= (state.timerVersion ?? -1) {
                        await timer.update(content)
                    }
                } else {
                    let attributes = TimerAttributes(started: now, thread: request.stamp?.thread)
                    do {
                        current = try Activity.request(attributes: attributes, content: content,
                                                       pushType: request.stamp == nil ? nil : .token)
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
                    for await content in timer.contentUpdates {
                        guard !Task.isCancelled else { break }
                        if let thread = timer.attributes.thread {
                            guard let stamp = TimerStamp(thread, content.state.timerVersion),
                                  let decision = try? await TimerLedger.shared.reconcile(seen: [], active: [stamp]),
                                  !Task.isCancelled else { break }
                            if timer.content.state.timerVersion != stamp.version { continue }
                            if stamp.ended || decision.obsolete(stamp) {
                                await timer.end(nil, dismissalPolicy: .immediate)
                                break
                            }
                        }
                        self?.scheduleEnd(timer)
                    }
                }
                for await state in timer.activityStateUpdates {
                    guard !Task.isCancelled else { break }
                    if state == .ended || state == .dismissed {
                        if let stamp = TimerStamp(timer.attributes.thread, timer.content.state.timerVersion) {
                            do {
                                _ = try await TimerLedger.shared.reconcile(seen: [], active: [stamp])
                            } catch {
                                if !Task.isCancelled { Logger().error("Unable to record final timer revision") }
                            }
                        }
                        guard !Task.isCancelled else { break }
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
