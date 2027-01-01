import { emulateMedia, sendMouse } from '@web/test-runner-commands';

import { ensureTokensLoaded } from './dom.js';

const parkMouse = () => sendMouse({ type: 'move', position: [0, 0] });

/** Keep the driver settings on this page. Each case starts with a fresh pointer position. */
export function describePointerThemes(register: () => void): void {
    describe('pointer states', () => {
        before(async () => {
            await Promise.all([ensureTokensLoaded(), emulateMedia({ reducedMotion: 'reduce' }), parkMouse()]);
        });
        after(() => emulateMedia({ reducedMotion: 'no-preference' }));
        afterEach(parkMouse);

        for (const theme of ['light', 'dark']) {
            describe(theme, () => {
                const root = document.documentElement;
                let previous: string | null;
                before(() => {
                    previous = root.getAttribute('data-theme');
                    root.dataset.theme = theme;
                });
                after(() => {
                    if (previous === null) root.removeAttribute('data-theme');
                    else root.dataset.theme = previous;
                });
                register();
            });
        }
    });
}

export async function whilePressed(check: () => void): Promise<void> {
    await sendMouse({ type: 'down' });
    try {
        check();
    } finally {
        await sendMouse({ type: 'up' });
    }
}

/** WebKit exposes Touch but forbids constructing it. Support indexed access and item(). */
export function dispatchTouch(target: HTMLElement, type: string, clientX: number, clientY: number): void {
    const point = { identifier: 1, target, clientX, clientY };
    const active = type === 'touchstart' || type === 'touchmove';
    const init = { bubbles: true, composed: true, cancelable: true };
    let event: Event;
    try {
        const finger = new Touch(point);
        event = new TouchEvent(type, { ...init, changedTouches: [finger], touches: active ? [finger] : [] });
    } catch (error) {
        if (!(error instanceof TypeError)) throw error;
        const list = (present: boolean) => Object.assign(present ? [point] : [], {
            item: (i: number) => present && i === 0 ? point : null,
        });
        event = Object.assign(new Event(type, init), { changedTouches: list(true), touches: list(active) });
    }
    target.dispatchEvent(event);
}
