/**
 * Заголовок worktracker того же кегля и нижнего отступа, что page-header.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-button.js';
import '../../../../apps/worktracker/ui/components/worktracker-page-header.js';
import { type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/worktracker-page-title.png';
const TITLE = 'Входящие';

function loadTokens() {
    return new Promise<void>((resolve, reject) => {
        const existing = document.querySelector(`link[rel="stylesheet"][href="${TOKENS_HREF}"]`);
        if (existing) {
            resolve();
            return;
        }
        const link = document.createElement('link');
        link.rel = 'stylesheet';
        link.href = TOKENS_HREF;
        link.onload = () => resolve();
        link.onerror = () => reject(new Error(`tokens.css: ${TOKENS_HREF}`));
        document.head.appendChild(link);
    });
}

function titleOf(selector: string): HTMLElement {
    const host = document.querySelector(selector);
    if (!(host instanceof HTMLElement) || host.shadowRoot === null) {
        throw new Error(`${selector} required`);
    }
    const title = host.shadowRoot.querySelector('.title');
    if (!(title instanceof HTMLElement)) throw new Error(`${selector} title required`);
    return title;
}

function metrics(node: HTMLElement) {
    const style = getComputedStyle(node);
    return { size: style.fontSize, weight: style.fontWeight, tracking: style.letterSpacing };
}

describe('worktracker page title', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await loadTokens();
        await setViewport({ width: 1600, height: 600 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('входящие стоят тем же заголовком, что и остров', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island style="display:block;width:640px;height:180px;">
                    <page-header id="island" title=${TITLE} subtitle="Остров"></page-header>
                </platform-island>
                <platform-island style="display:block;width:640px;height:180px;">
                    <worktracker-page-header id="inbox" title=${TITLE}>
                        <platform-button slot="actions" variant="primary" density="compact">Новая задача</platform-button>
                    </worktracker-page-header>
                </platform-island>
            </div>
        `);
        await waitUntil(
            () => titleOf('#island').textContent === TITLE && titleOf('#inbox').textContent === TITLE,
            'titles ready',
            { timeout: 4000 },
        );
        const island = metrics(titleOf('#island'));
        const inbox = metrics(titleOf('#inbox'));
        expect(inbox.size).to.equal(island.size);
        expect(inbox.weight).to.equal(island.weight);
        expect(inbox.tracking).to.equal(island.tracking);

        const islandHost = document.querySelector('#island');
        const inboxHost = document.querySelector('#inbox');
        if (!(islandHost instanceof HTMLElement) || !(inboxHost instanceof HTMLElement)) {
            throw new Error('headers required');
        }
        expect(getComputedStyle(inboxHost).marginBottom).to.equal(getComputedStyle(islandHost).marginBottom);

        const box = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
