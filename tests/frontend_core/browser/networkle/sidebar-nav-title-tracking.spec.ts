/**
 * Заголовок секции сайдбара NETWORKLE использует общие токены подписи.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { memoryCatalogOp } from '../../../../apps/networkle/ui/events/resources/memory.resource.js';
import { syncSupportResolveOp } from '@platform/lib/events/resources/sync-support.resource.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';
import networkleEn from '../../../../core/i18n/translations/en/networkle.json' with { type: 'json' };
import { namespacesResource } from '../../../../apps/networkle/ui/events/resources/namespaces.resource.js';
import { entityTypesResource } from '../../../../apps/networkle/ui/events/resources/entity-types.resource.js';
import '../../../../apps/networkle/ui/components/networkle-sidebar.js';

const SHOT = '/tmp/networkle-sidebar-nav-title-tracking.png';
const realRequest = platformWs.request;

function seedNetworkle() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, networkle: networkleEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'networkle' },
        { source: 'system' },
    );
}

describe('networkle sidebar nav title tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('networkle');
        platformWs.request = (opts) => {
            if (opts.type === 'networkle/namespaces/list_requested') {
                return Promise.resolve({
                    items: [{ name: 'sales', title: 'Продажи' }],
                    total: 1,
                    limit: 200,
                    offset: 0,
                });
            }
            if (opts.type === 'networkle/entity_types/list_requested') {
                return Promise.resolve({ items: [], total: 0, limit: 200, offset: 0 });
            }
            return Promise.resolve({});
        };
        bootstrapTestBus({ factories: [memoryCatalogOp, syncSupportResolveOp, namespacesResource, entityTypesResource] });
        seedNetworkle();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('заголовок организации стоит на общих токенах', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="probe" style="display:none;font-size:var(--text-xs);font-weight:var(--font-semibold);letter-spacing:var(--tracking-wide);"></span>
                <networkle-sidebar style="display:block;width:280px;"></networkle-sidebar>
            </div>
        `);
        seedNetworkle();
        await waitUntil(() => {
            const sidebar = document.querySelector('networkle-sidebar');
            const title = sidebar instanceof HTMLElement ? sidebar.shadowRoot?.querySelector('.nav-title') : null;
            const text = sidebar instanceof HTMLElement ? sidebar.shadowRoot?.textContent ?? '' : '';
            return title instanceof HTMLElement
                && title.textContent === 'Organization'
                && text.includes('Settings');
        }, 'networkle sidebar ready', { timeout: 4000 });

        const probe = document.querySelector('#probe');
        const sidebar = document.querySelector('networkle-sidebar');
        const title = sidebar instanceof HTMLElement ? sidebar.shadowRoot?.querySelector('.nav-title') : null;
        if (!(probe instanceof HTMLElement) || !(title instanceof HTMLElement)) {
            throw new Error('networkle nav title required');
        }
        const titleStyle = getComputedStyle(title);
        const probeStyle = getComputedStyle(probe);
        expect(titleStyle.letterSpacing).to.equal(probeStyle.letterSpacing);
        expect(titleStyle.fontSize).to.equal(probeStyle.fontSize);
        expect(titleStyle.fontWeight).to.equal(probeStyle.fontWeight);

        const section = title.parentElement;
        if (!(section instanceof HTMLElement)) throw new Error('networkle org section required');
        const box = section.getBoundingClientRect();
        if (box.y < 0 || box.height < 40) {
            throw new Error(`org section box ${box.x},${box.y} ${box.width}x${box.height}`);
        }
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: Math.max(0, box.x - 16),
            y: Math.max(0, box.y - 16),
            width: box.width + 32,
            height: box.height + 32,
        });
        void stage;
    });
});
