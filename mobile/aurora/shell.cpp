#include <auroraapp.h>
#include <webenginecontext.h>
#include <QtDBus>
#include <QtQuick>

class Launcher final : public QObject {
    Q_OBJECT
    Q_CLASSINFO("D-Bus Interface", "@id@")
public:
    Q_INVOKABLE bool allowed(const QString &address, const QStringList &hosts) const {
        const QUrl url(address, QUrl::StrictMode);
        if (!url.isValid() || url.scheme() != "https" || !url.userInfo().isEmpty()
                || url.port(443) != 443 || url.host().isEmpty()) return false;
        for (const auto &host : hosts) {
            if (host.startsWith("*.") ? url.host().endsWith(host.mid(1)) : url.host() == host) return true;
        }
        return false;
    }
public slots:
    Q_SCRIPTABLE void Open(const QString &url) {
        static const QRegularExpression callback("^" + QRegularExpression::escape(QStringLiteral("@id@://login?ticket="))
                                                 + QStringLiteral("[A-Za-z0-9_-]{43}\\z"));
        if (callback.match(url).hasMatch())
            emit login(url);
        if (url.isEmpty()) emit activate();
    }
signals:
    void login(QString url);
    void activate();
};

int main(int argc, char *argv[]) {
    QCoreApplication::setAttribute(Qt::AA_ShareOpenGLContexts);
    QScopedPointer<QGuiApplication> app(Aurora::Application::application(argc, argv));
    app->setOrganizationName(QStringLiteral("@org@"));
    app->setApplicationName(QStringLiteral("@app@"));
    Launcher launcher;
    auto bus = QDBusConnection::sessionBus();
    const QString id = QStringLiteral("@id@");
    if (!bus.registerService(id)) {
        QDBusInterface existing(id, "/", id, bus);
        if (!existing.isValid()) return 1;
        existing.call("Open", app->arguments().value(1));
        return 0;
    }
    if (!bus.registerObject("/", &launcher, QDBusConnection::ExportScriptableSlots)) return 1;
    Aurora::WebView::WebEngineContext::InitBrowser(argc, argv);
    QScopedPointer<QQuickView> view(Aurora::Application::createView());
    view->rootContext()->setContextProperty("launcher", &launcher);
    view->setSource(Aurora::Application::pathTo(QStringLiteral("qml/Shell.qml")));
    if (view->status() == QQuickView::Error) return 1;
    view->show();
    return app->exec();
}
#include "main.moc"
