import type { ReactiveControllerHost } from 'lit';

/** Measure DOM update cost independently of network time. No content or task IDs enter User Timing. */
export function observeStreamRender(host: ReactiveControllerHost, surface: 'search' | 'conversation', active: () => boolean) {
    const name = `linnex.a2a.${surface}.render`;
    let start: number | null = null;
    host.addController({
        hostUpdate() {
            start = active() ? performance.now() : null;
        },
        hostUpdated() {
            if (start === null) return;
            performance.clearMeasures(name);
            performance.measure(name, { start });
            start = null;
        },
    });
}
