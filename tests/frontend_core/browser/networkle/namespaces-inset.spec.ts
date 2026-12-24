/**
 * Пространства NETWORKLE не добавляют второе поле поверх отступа острова.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { headerTitle, inset } from '../helpers/page-header.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { namespacesResource } from '../../../../apps/networkle/ui/events/resources/namespaces.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/networkle/ui/pages/namespaces-page.js';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/networkle-namespaces-inset.png';
const TITLE = 'Namespaces';
const realRequest = platformWs.request;

describe('networkle namespaces inset', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        platformWs.request = (opts) => {
            if (opts.type.endsWith('list_requested')) {
                return Promise.resolve({ items: [], total: 0, limit: 200, offset: 0 });
            }
            return Promise.resolve({});
        };
        await bootstrapLocalizedTestBus('networkle', { factories: [namespacesResource] }, 'en');
        await ensureTokensLoaded();
        await setViewport({ width: 1400, height: 800 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('пространства начинаются с того же края, что и заголовок острова', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island id="ref" style="display:block;width:520px;height:220px;">
                    <page-header id="ref-header" title=${TITLE} subtitle="Остров"></page-header>
                </platform-island>
                <platform-island id="namespaces-island" style="display:block;width:520px;height:420px;">
                    <networkle-namespaces-page style="display:block;height:100%;"></networkle-namespaces-page>
                </platform-island>
            </div>
        `);
        await waitUntil(
            () => headerTitle('#ref-header')?.textContent === TITLE
                && headerTitle('networkle-namespaces-page')?.textContent === TITLE
                && document.querySelector('networkle-namespaces-page')?.shadowRoot?.querySelector('platform-empty-state')?.getAttribute('title') === 'No namespaces yet. Create the first one.',
            'namespaces ready',
            { timeout: 4000 },
        );
        const reference = headerTitle('#ref-header');
        const namespaces = headerTitle('networkle-namespaces-page');
        if (reference === null || namespaces === null) throw new Error('titles required');
        expect(inset(namespaces, '#namespaces-island')).to.equal(inset(reference, '#ref'));
        expect(inset(namespaces, '#namespaces-island')).to.be.greaterThan(0);

        const page = document.querySelector('networkle-namespaces-page');
        if (!(page instanceof HTMLElement) || page.shadowRoot === null) throw new Error('page required');
        const header = page.shadowRoot.querySelector('page-header');
        const body = page.shadowRoot.querySelector('.body');
        if (!(header instanceof HTMLElement) || !(body instanceof HTMLElement)) throw new Error('layout required');
        expect(getComputedStyle(header).paddingLeft).to.equal('0px');
        expect(getComputedStyle(body).paddingLeft).to.equal('0px');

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
