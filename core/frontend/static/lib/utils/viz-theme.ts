import type { PlatformElement } from '../platform-element/index.js';

/** Canvas and generated SVG keep resolved colors until the engine renders again. */
export function watchVizTheme(host: PlatformElement, refresh: () => void): void {
    const observer = new MutationObserver(() => {
        if (host.isConnected) refresh();
    });
    host.addController({
        hostConnected() {
            observer.observe(host.ownerDocument.documentElement, {
                attributeFilter: ['data-theme', 'data-platform-theme-lock'],
            });
        },
        hostDisconnected() { observer.disconnect(); },
    });
}

export function vizColors(host: HTMLElement) {
    const styles = getComputedStyle(host);
    return (name: string, fallback: string): string => styles.getPropertyValue(name).trim() || fallback;
}
