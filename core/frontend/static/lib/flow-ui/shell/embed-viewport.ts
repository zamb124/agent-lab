import type { ReactiveControllerHost } from 'lit';

/** iOS pans the visual viewport on focus. Keep offsets local to the embed. */
export function trackEmbedViewport(host: HTMLElement & ReactiveControllerHost) {
    const viewport = globalThis.visualViewport;
    if (!viewport) return;
    const sync = () => {
        // Safari can report a negative height after rotating with the keyboard open.
        // Keep the input at the visible edge until the viewport recovers.
        if (viewport.scale === 1 && viewport.height < 150) {
            host.style.setProperty('--embed-compact', '1');
        } else {
            host.style.removeProperty('--embed-compact');
        }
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
            globalThis.addEventListener('resize', sync);
            viewport.addEventListener('resize', sync);
            viewport.addEventListener('scroll', sync);
        },
        hostDisconnected() {
            globalThis.removeEventListener('resize', sync);
            viewport.removeEventListener('resize', sync);
            viewport.removeEventListener('scroll', sync);
        },
    });
}
