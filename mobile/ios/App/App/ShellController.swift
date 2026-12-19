import AuthenticationServices
import Capacitor
import Network
import UIKit
import WebKit
import os

final class ShellController: CAPBridgeViewController, ASWebAuthenticationPresentationContextProviding {
    private let cover = UIView()
    private let progress = UIActivityIndicatorView(style: .large)
    private let message = UILabel()
    private let retry = UIButton(type: .system)
    private var timers: [Timer] = []
    private var navigation = 0
    private let start = ProcessInfo.processInfo.systemUptime
    private var first = true
    private var auth: ASWebAuthenticationSession?
    private let events = NavigationEvents()
    private let network = NWPathMonitor()
    private var offline = false
    private var retried = false

    deinit { network.cancel() }

    override func capacitorDidLoad() {
        guard let bridge, let webView else { preconditionFailure("Missing bridge") }
        bridge.registerPluginInstance(ShellPlugin())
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
        message.font = .preferredFont(forTextStyle: .body)
        message.adjustsFontForContentSizeCategory = true
        message.textColor = .white
        message.numberOfLines = 0
        message.textAlignment = .center
        retry.configuration = .filled()
        retry.setTitle("Повторить", for: .normal)
        retry.addTarget(self, action: #selector(restart), for: .touchUpInside)
        let stack = UIStackView(arrangedSubviews: [progress, message, retry])
        stack.axis = .vertical
        stack.alignment = .center
        stack.spacing = 18
        stack.translatesAutoresizingMaskIntoConstraints = false
        cover.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.centerXAnchor.constraint(equalTo: cover.centerXAnchor),
            stack.centerYAnchor.constraint(equalTo: cover.centerYAnchor),
            stack.widthAnchor.constraint(lessThanOrEqualTo: cover.safeAreaLayoutGuide.widthAnchor, constant: -40),
            retry.heightAnchor.constraint(greaterThanOrEqualToConstant: 48)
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

    func begin() {
        guard let config = bridge?.config.getPluginConfig("LinnexShell") else { return }
        navigation += 1
        cancelTimers()
        retry.isHidden = true
        message.isHidden = true
        progress.startAnimating()
        if first { cover.isHidden = false }
        else { after(0.25) { $0.cover.isHidden = false } }
        after(Double(config.getInt("progressMs", 0)) / 1000) {
            $0.message.text = "Подключаемся…"
            $0.message.isHidden = false
        }
        after(Double(config.getInt("retryMs", 0)) / 1000) {
            $0.message.text = "Загрузка занимает больше времени, чем обычно"
            $0.retry.isHidden = false
            UIAccessibility.post(notification: .screenChanged, argument: $0.message)
        }
        // A slow response is not a navigation failure. Keep waiting for the
        // current document and leave retry available, as on Android.
        after(Double(config.getInt("timeoutMs", 0)) / 1000) { host in
            if host.offline {
                host.failed()
                return
            }
            host.message.text = "Загрузка продолжается. Проверьте подключение к интернету."
            UIAccessibility.post(notification: .announcement, argument: host.message.text)
        }
    }

    func failed() {
        cancelTimers()
        cover.isHidden = false
        progress.stopAnimating()
        message.text = "Не удалось открыть приложение"
        message.isHidden = false
        retry.isHidden = false
        UIAccessibility.post(notification: .screenChanged, argument: message)
    }

    @objc private func restart() {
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
                let duration = Int((ProcessInfo.processInfo.systemUptime - self.start) * 1000)
                Logger().info("first_route_ms=\(duration)")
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
        host?.begin()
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
    let pluginMethods: [CAPPluginMethod] = ["frame", "modal", "authenticate"].map {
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
