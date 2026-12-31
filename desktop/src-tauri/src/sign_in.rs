//! Unprivileged, temporary sign-in window. Only the main window has desktop IPC.
use std::time::Duration;

use linnex_core::auth_store::Credentials;
use linnex_core::login::{browser_login_with_opener, open_browser, LoginError};
use linnex_core::{brand, device};
use tauri::webview::NewWindowResponse;
use tauri::{AppHandle, Manager, Url, WebviewUrl, WebviewWindowBuilder, WindowEvent};
use tokio::sync::oneshot;

use crate::host::lock;
use crate::lifecycle::MAIN_WINDOW;

const SIGN_IN: &str = "sign-in";
const TIMEOUT: Duration = Duration::from_secs(600);

fn allowed_navigation(url: &Url, platform: &Url, port: u16) -> bool {
    if !url.username().is_empty() || url.password().is_some() {
        return false;
    }
    if url.origin() == platform.origin() {
        return true;
    }
    if url.scheme() == "http" {
        return url.host_str() == Some("127.0.0.1")
            && url.port_or_known_default() == Some(port)
            && url.path() == "/auth/callback";
    }
    if url.scheme() != "https" || url.port().is_some() {
        return false;
    }
    let Some(host) = url.host_str() else {
        return false;
    };
    let Some(base) = platform.host_str() else {
        return false;
    };
    // Company selection may move to the company's subdomain. No external
    // protocol handlers, popups or navigation back into the local app.
    [base, "yandex.ru", "yandex.com", "ya.ru"]
        .iter()
        .any(|domain| host == *domain || host.ends_with(&format!(".{domain}")))
}

// The platform has already created OAuth state and bound the original PKCE
// request to it. Only hand the provider's authorization endpoint to the OS.
fn external_oauth(url: &Url, platform: &Url) -> bool {
    if url.scheme() != "https"
        || url.port().is_some()
        || !url.username().is_empty()
        || url.password().is_some()
        || url.fragment().is_some()
    {
        return false;
    }
    let provider = match (url.host_str(), url.path()) {
        (Some("id.vk.ru"), "/authorize") => "vk",
        (Some("id.sber.ru"), "/CSAFront/oidc/authorize.do") => "sber",
        (Some("accounts.google.com"), "/o/oauth2/auth" | "/o/oauth2/v2/auth") => "google",
        (Some("github.com"), "/login/oauth/authorize") => "github",
        (Some("appleid.apple.com"), "/auth/authorize") => "apple",
        _ => return false,
    };
    let mut redirects = url.query_pairs().filter(|(key, _)| key == "redirect_uri");
    let expected = format!(
        "{}/auth/callback/{provider}",
        platform.origin().ascii_serialization()
    );
    redirects.next().is_some_and(|(_, value)| value == expected)
        && redirects.next().is_none()
        && url
            .query_pairs()
            .any(|(key, value)| key == "state" && !value.is_empty())
}

fn open(
    app: &AppHandle,
    address: &str,
    closed: oneshot::Sender<()>,
    external: oneshot::Sender<Url>,
) -> Result<(), LoginError> {
    let mut url = Url::parse(address).map_err(|err| LoginError::Browser(err.to_string()))?;
    if url.scheme() != "https"
        && !(url.scheme() == "http" && matches!(url.host_str(), Some("localhost" | "127.0.0.1")))
    {
        return Err(LoginError::Browser("insecure sign-in origin".into()));
    }
    let port = url
        .query_pairs()
        .find(|(key, _)| key == "callback_port")
        .and_then(|(_, value)| value.parse::<u16>().ok())
        .ok_or_else(|| LoginError::Browser("missing callback port".into()))?;
    url.query_pairs_mut().append_pair("client", "desktop");
    let platform = url.clone();
    let parent = app
        .get_webview_window(MAIN_WINDOW)
        .ok_or_else(|| LoginError::Browser("main window missing".into()))?;
    let external = std::sync::Mutex::new(Some(external));
    let window = WebviewWindowBuilder::new(app, SIGN_IN, WebviewUrl::External(url))
        .parent(&parent)
        .map_err(|err| LoginError::Browser(err.to_string()))?
        .title(brand::PRODUCT_NAME)
        .inner_size(520.0, 700.0)
        .min_inner_size(360.0, 480.0)
        .center()
        .incognito(true)
        .on_new_window(|_, _| NewWindowResponse::Deny)
        .on_download(|_, _| false)
        .on_navigation(move |next| {
            if allowed_navigation(next, &platform, port) {
                return true;
            }
            if external_oauth(next, &platform) {
                if let Some(sender) = lock(&external).take() {
                    if sender.send(next.clone()).is_err() {
                        tracing::debug!("sign-in already finished");
                    }
                }
            }
            false
        })
        .build()
        .map_err(|err| LoginError::Browser(err.to_string()))?;
    let closed = std::sync::Mutex::new(Some(closed));
    window.on_window_event(move |event| {
        if matches!(event, WindowEvent::Destroyed) {
            if let Some(sender) = lock(&closed).take() {
                if sender.send(()).is_err() {
                    tracing::debug!("sign-in already finished");
                }
            }
        }
    });
    Ok(())
}

pub async fn run(app: &AppHandle) -> Result<Option<Credentials>, LoginError> {
    let (closed, cancelled) = oneshot::channel();
    let (external, launch) = oneshot::channel();
    let host = brand::platform_host();
    let device = device::device_name();
    let mut opened = false;
    let result = {
        let login = browser_login_with_opener(&host, &device, TIMEOUT, |url| {
            open(app, url, closed, external)?;
            opened = true;
            Ok(())
        });
        // Keep the listener alive while the system browser is in front. Closing
        // the child window cancels either flow, including a stalled provider.
        let browser = async {
            if let Ok(url) = launch.await {
                tokio::task::spawn_blocking(move || open_browser(url.as_str()))
                    .await
                    .map_err(|err| LoginError::Browser(err.to_string()))??;
            }
            Ok::<(), LoginError>(())
        };
        tokio::select! {
            biased;
            result = login => result.map(Some),
            Ok(()) = cancelled => Ok(None),
            Err(error) = browser => Err(error),
        }
    };
    if opened {
        if let Some(window) = app.get_webview_window(SIGN_IN) {
            if let Err(error) = window.destroy() {
                tracing::warn!(%error, "could not close sign-in window");
            }
        }
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn browser_is_only_used_for_external_oauth() -> Result<(), Box<dyn std::error::Error>> {
        let platform = Url::parse(brand::DEFAULT_HOST)?.join("/desktop-auth")?;
        for (provider, endpoint) in [
            ("vk", "id.vk.ru/authorize"),
            ("sber", "id.sber.ru/CSAFront/oidc/authorize.do"),
            ("google", "accounts.google.com/o/oauth2/auth"),
            ("github", "github.com/login/oauth/authorize"),
            ("apple", "appleid.apple.com/auth/authorize"),
        ] {
            let mut target = Url::parse(&format!("https://{endpoint}?state=nonce"))?;
            target.query_pairs_mut().append_pair(
                "redirect_uri",
                platform
                    .join(&format!("/auth/callback/{provider}"))?
                    .as_str(),
            );
            assert!(!allowed_navigation(&target, &platform, 1234));
            assert!(external_oauth(&target, &platform));
            target
                .query_pairs_mut()
                .append_pair("redirect_uri", "https://invalid.example");
            assert!(!external_oauth(&target, &platform));
        }
        for endpoint in [
            "https://oauth.yandex.ru/authorize",
            "https://id.vk.ru.invalid/authorize",
            "https://id.sber.ru.invalid/CSAFront/oidc/authorize.do",
            "https://github.com/login/oauth/authorize/other",
            "https://github.com.invalid/login/oauth/authorize",
            "http://github.com/login/oauth/authorize",
            "https://github.com:8443/login/oauth/authorize",
        ] {
            let mut target = Url::parse(endpoint)?;
            target
                .query_pairs_mut()
                .append_pair("state", "nonce")
                .append_pair(
                    "redirect_uri",
                    platform.join("/auth/callback/github")?.as_str(),
                );
            assert!(!external_oauth(&target, &platform));
        }
        Ok(())
    }

    #[test]
    fn navigation_is_scoped_to_sign_in() -> Result<(), Box<dyn std::error::Error>> {
        let platform = Url::parse("https://app.example/desktop-auth")?;
        for target in [
            "https://app.example/desktop-auth",
            "https://acme.app.example/desktop-auth",
            "https://passport.yandex.ru/auth",
            "https://oauth.yandex.ru/authorize",
            "http://127.0.0.1:39281/auth/callback?code=a&state=b",
        ] {
            assert!(allowed_navigation(&Url::parse(target)?, &platform, 39281));
        }
        for target in [
            "tauri://localhost/companion.html",
            "https://tauri.localhost/",
            "file:///etc/hosts",
            "https://evilapp.example",
            "https://yandex.ru.invalid",
            "http://127.0.0.1:39282/auth/callback",
            "http://127.0.0.1:39281/other",
            "http://app.example",
            "https://app.example@evil.example",
        ] {
            assert!(!allowed_navigation(&Url::parse(target)?, &platform, 39281));
        }
        Ok(())
    }
}
