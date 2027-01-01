import AuthenticationServices
import Capacitor
import Network
import UIKit
import WebKit
import os

final class ShellController: CAPBridgeViewController, ASWebAuthenticationPresentationContextProviding {
    fileprivate var pushActions: PushActions?
    private let cover = UIView()
    private let progress = UIActivityIndicatorView(style: .large)
    private let message = UILabel()
    private let hint = UILabel()
    private let retry = UIButton(type: .system)
    private var timers: [Timer] = []
    private var navigation = 0
    private let start = ProcessInfo.processInfo.systemUptime
    private var elapsed: Int { Int((ProcessInfo.processInfo.systemUptime - start) * 1000) }
    private var panelMs = 0
    private var entryMs = 0
    private var remoteMs = 0
    private var retryMs = 0
    private var first = true
    private var auth: ASWebAuthenticationSession?
    private let events = NavigationEvents()
    private let network = NWPathMonitor()
    private var offline = false
    private var retried = false

    deinit { network.cancel() }

    override func capacitorDidLoad() {
        guard let bridge, let webView else { preconditionFailure("Missing bridge") }
        let shell = ShellPlugin()
        bridge.registerPluginInstance(shell)
        if let handler = bridge.notificationRouter.pushNotificationHandler {
            pushActions = PushActions(handler, shell: shell)
            bridge.notificationRouter.pushNotificationHandler = pushActions
        }
        events.host = self
        events.delegate = webView.navigationDelegate
        webView.navigationDelegate = events
        webView.allowsBackForwardNavigationGestures = true
        webView.underPageBackgroundColor = webView.backgroundColor
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        network.pathUpdateHandler = { [weak self] path in
            guard let self else { return }
            let restored = self.offline && path.status == .satisfied
            self.offline = path.status != .satisfied
            if restored && !self.retried && !self.retry.isHidden && !self.cover.isHidden {
                self.retried = true
                self.restart()
            }
        }
        network.start(queue: .main)
        cover.backgroundColor = view.backgroundColor
        cover.frame = view.bounds
        cover.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        cover.accessibilityViewIsModal = true
        view.addSubview(cover)
        progress.color = UIColor(red: 0.65, green: 0.69, blue: 1, alpha: 1)
        progress.accessibilityLabel = "Открываем приложение"
        for label in [message, hint] {
            label.adjustsFontForContentSizeCategory = true
            label.numberOfLines = 0
            label.textAlignment = .center
        }
        message.font = UIFontMetrics(forTextStyle: .title2).scaledFont(for: .systemFont(ofSize: 22, weight: .bold))
        message.textColor = .white
        hint.font = .preferredFont(forTextStyle: .callout)
        hint.textColor = UIColor(red: 0.75, green: 0.76, blue: 0.81, alpha: 1)
        var action = UIButton.Configuration.filled()
        let shell = bridge?.config.getPluginConfig("LinnexShell")
        action.title = shell?.getString("retryTitle")
        action.image = UIImage(systemName: "arrow.clockwise", withConfiguration: UIImage.SymbolConfiguration(pointSize: 17, weight: .semibold))
        action.imagePadding = CGFloat(shell?.getInt("retryIconGap", 0) ?? 0)
        action.cornerStyle = .capsule
        action.contentInsets = .init(top: 14, leading: 32, bottom: 14, trailing: 32)
        action.baseForegroundColor = UIColor(red: 0.10, green: 0.10, blue: 0.20, alpha: 1)
        action.baseBackgroundColor = UIColor(red: 0.73, green: 0.74, blue: 1, alpha: 1)
        action.background.strokeColor = UIColor.white.withAlphaComponent(0.38)
        action.background.strokeWidth = 1
        retry.configuration = action
        retry.layer.shadowColor = progress.color?.cgColor
        retry.layer.shadowOpacity = 0.16
        retry.layer.shadowOffset = CGSize(width: 0, height: 5)
        retry.layer.shadowRadius = 14
        retry.addTarget(self, action: #selector(restart), for: .touchUpInside)
        let stack = UIStackView(arrangedSubviews: [progress, message, hint, retry])
        stack.axis = .vertical
        stack.alignment = .center
        stack.spacing = 16
        stack.setCustomSpacing(8, after: message)
        stack.setCustomSpacing(24, after: hint)
        stack.translatesAutoresizingMaskIntoConstraints = false
        cover.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.centerXAnchor.constraint(equalTo: cover.centerXAnchor),
            stack.centerYAnchor.constraint(equalTo: cover.centerYAnchor),
            stack.widthAnchor.constraint(lessThanOrEqualTo: cover.safeAreaLayoutGuide.widthAnchor, constant: -40),
            hint.widthAnchor.constraint(lessThanOrEqualToConstant: 284),
            retry.heightAnchor.constraint(greaterThanOrEqualToConstant: CGFloat(shell?.getInt("retryMinHeight", 0) ?? 0))
        ])
        begin()
    }

    private func cancelTimers() {
        timers.forEach { $0.invalidate() }
        timers.removeAll()
    }

    private func after(_ seconds: Double, _ action: @escaping (ShellController) -> Void) {
        timers.append(Timer.scheduledTimer(withTimeInterval: seconds, repeats: false) { [weak self] _ in
            if let self { action(self) }
        })
    }

    func entryRequested() {
        if entryMs == 0 { entryMs = elapsed }
    }

    func begin(remote: Bool = false) {
        guard let config = bridge?.config.getPluginConfig("LinnexShell") else { return }
        navigation += 1
        if remote && remoteMs == 0 { remoteMs = elapsed }
        // Invalidate the previous frame on each hop, keep one user-visible deadline.
        guard timers.isEmpty else { return }
        if panelMs == 0 { panelMs = elapsed }
        retry.isHidden = true
        message.isHidden = true
        hint.isHidden = true
        progress.startAnimating()
        if first { cover.isHidden = false }
        else { after(0.25) { $0.cover.isHidden = false } }
        after(Double(config.getInt("progressMs", 0)) / 1000) {
            $0.message.text = config.getString("loadingTitle")
            $0.message.isHidden = false
        }
        after(Double(config.getInt("retryMs", 0)) / 1000) {
            $0.showRetry(title: "slowTitle", detail: "slowHint")
            if $0.first && $0.retryMs == 0 { $0.retryMs = $0.elapsed }
        }
        // A slow response is not a navigation failure. Keep waiting for the
        // current document and leave retry available, as on Android.
        after(Double(config.getInt("timeoutMs", 0)) / 1000) { host in
            if host.offline {
                host.failed()
                return
            }
            host.hint.text = config.getString("connectionHint")
            UIAccessibility.post(notification: .announcement, argument: host.hint.text)
        }
    }

    private func showRetry(title: String, detail: String) {
        guard let config = bridge?.config.getPluginConfig("LinnexShell") else { return }
        message.text = config.getString(title)
        hint.text = config.getString(detail)
        message.isHidden = false
        hint.isHidden = false
        retry.isHidden = false
        UIAccessibility.post(notification: .screenChanged, argument: message)
    }

    func failed() {
        cancelTimers()
        cover.isHidden = false
        progress.stopAnimating()
        showRetry(title: "failedTitle", detail: "connectionHint")
    }

    @objc private func restart() {
        cancelTimers()
        begin()
        loadWebView()
    }

    func rendered(_ id: String) {
        let current = navigation
        webView?.evaluateJavaScript("window.__PLATFORM_BRAND__ && document.documentElement.dataset.linnexFrame") { [weak self] value, _ in
            guard let self, current == self.navigation, value as? String == id else { return }
            self.cancelTimers()
            self.retried = false
            self.cover.isHidden = true
            self.progress.stopAnimating()
            if self.first {
                Logger().info("first_route_ms=\(self.elapsed) panel_ms=\(self.panelMs) remote_ms=\(self.remoteMs) retry_ms=\(self.retryMs) entry_ms=\(self.entryMs)")
                self.first = false
            }
        }
    }

    func presentationAnchor(for session: ASWebAuthenticationSession) -> ASPresentationAnchor {
        guard let window = view.window else { preconditionFailure("Login requires a visible window") }
        return window
    }

    func authenticate(_ url: URL, call: CAPPluginCall) {
        guard auth == nil, let scheme = Bundle.main.bundleIdentifier, view.window != nil else {
            call.reject("Login unavailable")
            return
        }
        let session = ASWebAuthenticationSession(url: url, callbackURLScheme: scheme) { [weak self] callback, error in
            self?.auth = nil
            if let callback, callback.scheme == scheme, callback.host == "login" {
                call.resolve(["url": callback.absoluteString])
            } else if (error as? ASWebAuthenticationSessionError)?.code == .canceledLogin {
                call.resolve(["cancelled": true])
            } else {
                call.reject("Authentication failed")
            }
        }
        session.presentationContextProvider = self
        auth = session
        if !session.start() {
            auth = nil
            call.reject("Cannot open login")
        }
    }
}

// Keep Capacitor responsible for navigation policy, JS messages and WebKit recovery.
private final class NavigationEvents: NSObject, WKNavigationDelegate {
    weak var host: ShellController?
    weak var delegate: WKNavigationDelegate?

    override func responds(to selector: Selector!) -> Bool {
        super.responds(to: selector) || delegate?.responds(to: selector) == true
    }

    override func forwardingTarget(for selector: Selector!) -> Any? { delegate }

    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
        delegate?.webView?(webView, didStartProvisionalNavigation: navigation)
        host?.begin(remote: webView.url?.scheme == "https")
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        delegate?.webView?(webView, didFailProvisionalNavigation: navigation, withError: error)
        if (error as NSError).code != NSURLErrorCancelled { host?.failed() }
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        delegate?.webView?(webView, didFail: navigation, withError: error)
        if (error as NSError).code != NSURLErrorCancelled { host?.failed() }
    }
}

@objc(ShellPlugin)
final class ShellPlugin: CAPPlugin, CAPBridgedPlugin {
    let identifier = "ShellPlugin"
    let jsName = "LinnexShell"
    let pluginMethods: [CAPPluginMethod] = ["frame", "modal", "authenticate", "timerRegistration", "clearTimer"].map {
        CAPPluginMethod(name: $0, returnType: CAPPluginReturnPromise)
    }

    // WebKit may hand an internal GET (including location.replace) to a sibling
    // app. Issue it in this WebView and allow its policy callback exactly once.
    private var pendingLoad: URL?

    override func shouldOverrideLoad(_ action: WKNavigationAction) -> NSNumber? {
        guard action.targetFrame?.isMainFrame != false, action.sourceFrame.isMainFrame,
              action.navigationType == .linkActivated || action.navigationType == .other,
              !action.shouldPerformDownload, action.request.httpMethod == "GET",
              let url = action.request.url, url.scheme == "https", let host = url.host,
              let bridge, let webView = bridge.webView, bridge.config.shouldAllowNavigation(to: host)
        else { return nil }
        (bridge.viewController as? ShellController)?.entryRequested()
        if action.navigationType == .other && pendingLoad == url {
            pendingLoad = nil
            return nil
        }
        var request = action.request
        let shell = bridge.config.getPluginConfig("LinnexShell")
        if let origin = shell.getString("origin"), url.absoluteString == origin + "/",
           let entry = shell.getString("entry") {
            request.url = URL(string: entry)
        }
        pendingLoad = request.url
        webView.load(request)
        return true
    }

    @objc func timerRegistration(_ call: CAPPluginCall) {
        DispatchQueue.main.async {
            let actions = (self.bridge?.viewController as? ShellController)?.pushActions
            call.resolve(actions?.registration() ?? [:])
        }
    }

    @objc func clearTimer(_ call: CAPPluginCall) {
        Task { @MainActor in
            await (self.bridge?.viewController as? ShellController)?.pushActions?.clear()
            call.resolve()
        }
    }

    @objc func frame(_ call: CAPPluginCall) {
        DispatchQueue.main.async {
            guard let controller = self.bridge?.viewController as? ShellController, let id = call.getString("id") else {
                call.reject("Missing frame")
                return
            }
            controller.rendered(id)
            call.resolve()
        }
    }

    @objc func modal(_ call: CAPPluginCall) {
        DispatchQueue.main.async {
            self.bridge?.webView?.allowsBackForwardNavigationGestures = call.getBool("open") == false
            call.resolve()
        }
    }

    @objc func authenticate(_ call: CAPPluginCall) {
        DispatchQueue.main.async {
            guard let controller = self.bridge?.viewController as? ShellController,
                  let address = call.getString("url"), let url = URL(string: address), url.scheme == "https" else {
                call.reject("Expected HTTPS")
                return
            }
            controller.authenticate(url, call: call)
        }
    }
}
