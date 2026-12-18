/**
 * Целевой href при открытии ссылки продукта из нативной оболочки (тот же origin — только path).
 */
export function hrefForDeepLinkNavigation(openedUrl: URL, currentOrigin: string): string {
    if (openedUrl.origin === currentOrigin && !openedUrl.pathname.startsWith('//')) {
        return openedUrl.pathname + openedUrl.search + openedUrl.hash;
    }
    return openedUrl.href;
}

/** Повторное открытие текущего адреса не должно перезапускать WebView с черновиком. */
export function navigateIfChanged(target: string): void {
    if (new URL(target, window.location.origin).href !== window.location.href) window.location.assign(target);
}
