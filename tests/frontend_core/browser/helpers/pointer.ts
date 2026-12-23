import { emulateMedia, sendMouse } from '@web/test-runner-commands';

import { ensureTokensLoaded } from './dom.js';

const parkMouse = () => sendMouse({ type: 'move', position: [0, 0] });

/** Keep the driver settings on this page. Each case starts with a fresh pointer position. */
export function describePointerThemes(register: () => void): void {
    describe('pointer states', () => {
        before(async () => {
            await ensureTokensLoaded();
            await emulateMedia({ reducedMotion: 'reduce' });
            await parkMouse();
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
