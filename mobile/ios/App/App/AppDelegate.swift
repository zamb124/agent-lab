import ActivityKit
import UIKit
import UserNotifications
import Capacitor

@UIApplicationMain
class AppDelegate: UIResponder, UIApplicationDelegate {

    var window: UIWindow?

    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        let russian = Locale.preferredLanguages.first?.hasPrefix("ru") == true
        let open = UNNotificationAction(identifier: "LINNEX_OPEN", title: russian ? "Открыть" : "Open",
                                        options: [.foreground, .authenticationRequired])
        let category = UNNotificationCategory(identifier: "LINNEX_OPEN", actions: [open],
                                               intentIdentifiers: [], options: [])
        var actions = [open]
        if #available(iOS 16.2, *), ActivityAuthorizationInfo().areActivitiesEnabled {
            actions.append(UNNotificationAction(identifier: PushActions.track,
                title: russian ? "Запустить таймер" : "Start timer",
                options: [.foreground, .authenticationRequired], icon: .init(systemImageName: "timer")))
            actions.append(UNNotificationAction(identifier: PushActions.openAndTrack,
                title: russian ? "Открыть с таймером" : "Open with timer",
                options: [.foreground, .authenticationRequired], icon: .init(systemImageName: "timer.circle")))
        }
        let timer = UNNotificationCategory(identifier: "LINNEX_TIMER", actions: actions,
                                            intentIdentifiers: [], options: [])
        UNUserNotificationCenter.current().setNotificationCategories([category, timer])
        return true
    }

    func application(_ app: UIApplication, open url: URL, options: [UIApplication.OpenURLOptionsKey: Any] = [:]) -> Bool {
        // Вызывается, когда приложение запущено через URL. Дополнительную обработку можно добавить здесь,
        // но если App API должен отслеживать открытия URL, сохраните этот вызов
        return ApplicationDelegateProxy.shared.application(app, open: url, options: options)
    }

    func application(_ application: UIApplication, continue userActivity: NSUserActivity, restorationHandler: @escaping ([UIUserActivityRestoring]?) -> Void) -> Bool {
        // Вызывается, когда приложение запущено через activity, включая Universal Links.
        // Дополнительную обработку можно добавить здесь, но если App API должен поддерживать
        // отслеживание открытий URL приложения, сохраните этот вызов
        return ApplicationDelegateProxy.shared.application(application, continue: userActivity, restorationHandler: restorationHandler)
    }

    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        NotificationCenter.default.post(name: .capacitorDidRegisterForRemoteNotifications, object: deviceToken)
    }

    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: Error) {
        NotificationCenter.default.post(name: .capacitorDidFailToRegisterForRemoteNotifications, object: error)
    }

}
