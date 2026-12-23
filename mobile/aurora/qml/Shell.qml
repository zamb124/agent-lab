import QtQuick 2.6
import Sailfish.Silica 1.0
import ru.auroraos.WebView 1.0
import "Profile.js" as Profile

ApplicationWindow {
    id: app
    allowedOrientations: Orientation.All
    initialPage: Component {
        Page {
            id: page
            property var settings: Profile.shell
            // loadHtml passes the local document through beforeUrlLoad as a data URL.
            readonly property string bootstrapUrl: "data:text/html;base64," + encodeURIComponent(Qt.btoa(settings.bootstrap))
            property int generation: 0
            property bool ready: false
            property bool loadError: false
            property bool timedOut: false
            readonly property bool failed: loadError || timedOut
            property bool slow: false
            property bool showProgress: false
            property string loginPage: ""
            function start() {
                generation++
                probe.stop()
                ready = loadError = timedOut = slow = showProgress = false
                loginPage = ""
                progress.restart()
                retry.restart()
                deadline.restart()
                web.loadHtml(page.settings.bootstrap)
            }
            function trusted(address) {
                return launcher.allowed(address, page.settings.hosts)
            }
            WebView {
                id: web
                anchors.fill: parent
                TouchInput { enabled: true }
                KeyboardInput { enabled: true }
                Component.onCompleted: {
                    userAgent = userAgent + page.settings.agent
                    page.start()
                }
                LoadRequestExtension {
                    enabled: true
                    nativeSchemeHandling: false
                    function beforeUrlLoad(target, userGesture, isRedirect) {
                        var value = target.url
                        if (value === page.bootstrapUrl || value === "about:blank" || page.trusted(value)) return true
                        if (!page.trusted(web.url)) return false
                        var prefix = "linnex-auth:"
                        if (value.indexOf(prefix) === 0) {
                            var external = decodeURIComponent(value.substring(prefix.length))
                            if (/^https:\/\/[^\s/@]+\//.test(external)) {
                                page.loginPage = web.url
                                Qt.openUrlExternally(external)
                            }
                        } else if (userGesture && /^(https:\/\/|mailto:|tel:)/.test(value)) {
                            Qt.openUrlExternally(value)
                        }
                        return false
                    }
                }
                onLoadStart: {
                    probe.stop()
                    page.generation++
                    page.loginPage = ""
                }
                onLoadError: {
                    if (errorCode !== -3 && url === web.url) page.loadError = true
                }
                onLoadFinished: {
                    if (!page.trusted(web.url)) return
                    if (httpStatusCode >= 400) page.loadError = true
                    else if (!page.ready) probe.restart()
                }
            }
            Connections {
                target: launcher
                onActivate: app.activate()
                onLogin: {
                    if (!page.loginPage || page.loginPage !== web.url || !page.trusted(web.url)) return
                    page.loginPage = ""
                    app.activate()
                    var check = "location.href === " + JSON.stringify(web.url)
                    web.runJavaScript(check + " && window.dispatchEvent(new CustomEvent('linnex-login',{detail:"
                                      + JSON.stringify(url) + "}))", function() {}, function() {})
                }
            }
            Timer {
                id: probe
                // A slow document can still render after the retry prompt appears.
                interval: page.timedOut ? 1000 : 80
                repeat: true
                triggeredOnStart: true
                onTriggered: {
                    if (page.ready || page.loadError || !page.trusted(web.url)) { stop(); return }
                    var sequence = page.generation
                    web.runJavaScript("document.documentElement.dataset.linnexFrame || ''", function(frame) {
                        if (sequence !== page.generation || page.ready || page.loadError || !frame) return
                        page.timedOut = false
                        page.ready = true
                        console.info("Linnex first frame")
                        probe.stop()
                        deadline.stop()
                        retry.stop()
                        progress.stop()
                    }, function() {})
                }
            }
            Timer { id: progress; interval: page.settings.progressMs; onTriggered: page.showProgress = true }
            Timer { id: retry; interval: page.settings.retryMs; onTriggered: page.slow = true }
            Timer { id: deadline; interval: page.settings.timeoutMs; onTriggered: page.timedOut = true }
            Rectangle {
                anchors.fill: parent
                color: page.settings.background
                visible: !page.ready || page.failed
                MouseArea { anchors.fill: parent }
                Column {
                    anchors.centerIn: parent
                    width: parent.width - 2 * Theme.horizontalPageMargin
                    spacing: Theme.paddingLarge
                    BusyIndicator {
                        anchors.horizontalCenter: parent.horizontalCenter
                        running: !page.ready && !page.failed
                        size: BusyIndicatorSize.Large
                    }
                    Label {
                        visible: page.showProgress || page.failed
                        width: parent.width
                        color: "white"
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.WordWrap
                        text: page.failed ? page.settings.failedTitle : page.slow ? page.settings.slowTitle : page.settings.loadingTitle
                    }
                    Label {
                        visible: page.failed || page.slow
                        width: parent.width
                        color: "#bcc1cd"
                        horizontalAlignment: Text.AlignHCenter
                        font.pixelSize: Theme.fontSizeSmall
                        wrapMode: Text.WordWrap
                        text: page.failed ? page.settings.connectionHint : page.settings.slowHint
                    }
                    Button {
                        visible: page.failed || page.slow
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: page.settings.retryTitle
                        onClicked: page.start()
                    }
                }
            }
        }
    }
}
