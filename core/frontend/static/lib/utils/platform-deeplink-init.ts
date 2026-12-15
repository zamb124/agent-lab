/**
 * Повторное открытие по ссылке (Mail / Safari): Capacitor App → тот же WebView.
 */
import { ownsMobileLink } from './mobile-product.js';
import { hrefForDeepLinkNavigation } from './platform-deeplink-paths.js';
import {
    isInternalProductNavigationUrl,
    isStandaloneOrNativeAppShell,
} from './native-app-shell.js';

export { hrefForDeepLinkNavigation } from './platform-deeplink-paths.js';

function _handleDeepLink(urlString: string | null | undefined): void {
    if (!urlString) {
        return;
    }
    let parsed: URL;
    try {
        parsed = new URL(urlString);
    } catch (error) {
        if (error instanceof TypeError) return;
        throw error;
    }
    const product = navigator.userAgent.match(/\bLinnexProduct\/([a-z0-9_-]+)/)?.[1];
    if (product && !ownsMobileLink(product, parsed)) return;
    if (!isInternalProductNavigationUrl(parsed)) {
        return;
    }
    const target = hrefForDeepLinkNavigation(parsed, window.location.origin);
    if (new URL(target, window.location.origin).href !== window.location.href) window.location.assign(target);
}

function installCapacitorAppUrlOpenListener(): void {
    if (typeof window === 'undefined') {
        return;
    }
    if (!isStandaloneOrNativeAppShell()) {
        return;
    }
    if (typeof window.Capacitor === 'undefined') {
        return;
    }
    if (typeof window.Capacitor.isNativePlatform === 'function' && !window.Capacitor.isNativePlatform()) {
        return;
    }

    void import('@capacitor/app').then(({ App }) => {
        // Тёплый старт: ссылки после того, как приложение уже открыто
        App.addListener('appUrlOpen', (event) => {
            if (!event?.url) {
                return;
            }
            _handleDeepLink(event.url);
        });
    });
}

installCapacitorAppUrlOpenListener();
