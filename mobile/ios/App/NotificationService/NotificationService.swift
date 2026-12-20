import UserNotifications

// A preview never needs a session, cookies, or access to the user's files.
final class NotificationService: UNNotificationServiceExtension {
    private let lock = NSLock()
    private var deliver: ((UNNotificationContent) -> Void)?
    private var fallback: UNNotificationContent?
    private var download: Task<Void, Never>?

    override func didReceive(_ request: UNNotificationRequest,
                             withContentHandler handler: @escaping (UNNotificationContent) -> Void) {
        guard let content = request.content.mutableCopy() as? UNMutableNotificationContent else {
            handler(request.content)
            return
        }
        if let value = content.userInfo["countdown"] as? String, let seconds = TimeInterval(value) {
            let end = Date(timeIntervalSince1970: seconds)
            if content.categoryIdentifier == "LINNEX_OPEN", end > Date(), end.timeIntervalSinceNow <= 8 * 3600 {
                content.categoryIdentifier = "LINNEX_TIMER"
            }
            content.subtitle = end.formatted(date: Calendar.current.isDateInToday(end) ? .omitted : .abbreviated,
                                             time: .shortened)
        }
        guard let image = content.userInfo["image"] as? String,
              let url = Preview.url(image) else {
            handler(content)
            return
        }
        let preview = content.userInfo["preview_jpeg"] as? String
        lock.lock()
        fallback = content
        deliver = handler
        download = Task {
            do {
                let original = try? await Preview.load(url)
                guard !Task.isCancelled,
                      let image = Preview.attachment(for: url, original: original, preview: preview) else { return finish() }
                let file = FileManager.default.temporaryDirectory
                    .appendingPathComponent(UUID().uuidString).appendingPathExtension(image.ext)
                try image.bytes.write(to: file, options: .atomic)
                let attachment = try UNNotificationAttachment(identifier: "preview", url: file)
                finish(attachment)
            } catch {
                finish()
            }
        }
        lock.unlock()
    }

    private func finish(_ attachment: UNNotificationAttachment? = nil) {
        lock.lock()
        let handler = deliver
        let content = fallback
        deliver = nil
        fallback = nil
        download?.cancel()
        download = nil
        lock.unlock()
        guard let handler, let content else { return }
        if let attachment, let rich = content.mutableCopy() as? UNMutableNotificationContent {
            rich.attachments = [attachment]
            handler(rich)
        } else {
            handler(content)
        }
    }

    override func serviceExtensionTimeWillExpire() { finish() }
}
