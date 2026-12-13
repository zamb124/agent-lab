import type { ReactiveControllerHost } from 'lit';

/** iOS pans the visual viewport on focus. Keep offsets local to the embed. */
export function trackEmbedViewport(host: HTMLElement & ReactiveControllerHost) {
    const viewport = globalThis.visualViewport;
    if (!viewport) return;
    const sync = () => {
        if (viewport.scale !== 1 || viewport.height <= 0) {
            host.style.removeProperty('--embed-top');
            host.style.removeProperty('--embed-height');
            return;
        }
        host.style.setProperty('--embed-top', `${viewport.offsetTop}px`);
        host.style.setProperty('--embed-height', `${viewport.height}px`);
    };
    host.addController({
        hostConnected() {
            sync();
            viewport.addEventListener('resize', sync);
            viewport.addEventListener('scroll', sync);
        },
        hostDisconnected() {
            viewport.removeEventListener('resize', sync);
            viewport.removeEventListener('scroll', sync);
        },
    });
}
