/**
 * Настройки пространства NETWORKLE не добавляют второе поле поверх отступа острова.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import networkleEn from '../../../../core/i18n/translations/en/networkle.json' with { type: 'json' };
import {
    namespacesResource,
    namespaceUpdateOp,
    namespaceEditabilityOp,
} from '../../../../apps/networkle/ui/events/resources/namespaces.resource.js';
import {
    entityTypesResource,
    entityTypeUpdateOp,
} from '../../../../apps/networkle/ui/events/resources/entity-types.resource.js';
import { templateSchemaOptionsOp } from '../../../../apps/networkle/ui/events/resources/templates.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/networkle/ui/pages/namespace-detail-page.js';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/networkle-namespace-detail-inset.png';
const TITLE = 'docs';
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

function headerTitle(hostSelector: string): HTMLElement | null {
    const host = document.querySelector(hostSelector);
    if (!(host instanceof HTMLElement) || host.shadowRoot === null) return null;
    const header = hostSelector === '#ref-header'
        ? host
        : host.shadowRoot.querySelector('page-header');
    if (!(header instanceof HTMLElement) || header.shadowRoot === null) return null;
    const title = header.shadowRoot.querySelector('.title');
    return title instanceof HTMLElement ? title : null;
}

function inset(title: HTMLElement, islandSelector: string): number {
    const island = document.querySelector(islandSelector);
    if (!(island instanceof HTMLElement)) throw new Error(`${islandSelector} required`);
    return Math.round(title.getBoundingClientRect().left - island.getBoundingClientRect().left);
}

describe('networkle namespace detail inset', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('networkle');
        platformWs.request = (opts) => {
            if (opts.type === 'networkle/namespaces/item_requested') {
                return Promise.resolve({ name: TITLE, description: '' });
            }
            if (opts.type === 'networkle/namespaces/editability_requested') {
                return Promise.resolve({
                    namespace: TITLE,
                    current_allowed_type_ids: [],
                    all_namespaces_type_ids: [],
                });
            }
            if (opts.type.endsWith('list_requested')) {
                return Promise.resolve({ items: [], total: 0, limit: 200, offset: 0 });
            }
            return Promise.resolve({});
        };
        bootstrapTestBus({
            factories: [
                namespacesResource,
                namespaceUpdateOp,
                namespaceEditabilityOp,
                entityTypesResource,
                entityTypeUpdateOp,
                templateSchemaOptionsOp,
            ],
        });
        seedNetworkle();
        await ensureTokensLoaded();
        await setViewport({ width: 1500, height: 800 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('настройки пространства начинаются с того же края, что и заголовок острова', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island id="ref" style="display:block;width:420px;height:220px;">
                    <page-header id="ref-header" title=${TITLE} subtitle="Остров"></page-header>
                </platform-island>
                <platform-island id="detail-island" style="display:block;width:760px;height:480px;">
                    <networkle-namespace-detail-page .itemId=${TITLE} style="display:block;height:100%;"></networkle-namespace-detail-page>
                </platform-island>
            </div>
        `);
        seedNetworkle();
        getPlatformBus().dispatch(
            'networkle/namespaces/list_loaded',
            { items: [{ name: TITLE, description: '' }], total: 1 },
            { source: 'system' },
        );
        await waitUntil(
            () => headerTitle('#ref-header')?.textContent === TITLE
                && headerTitle('networkle-namespace-detail-page')?.textContent === TITLE,
            'namespace detail ready',
            { timeout: 4000 },
        );
        const reference = headerTitle('#ref-header');
        const detail = headerTitle('networkle-namespace-detail-page');
        if (reference === null || detail === null) throw new Error('titles required');
        expect(inset(detail, '#detail-island')).to.equal(inset(reference, '#ref'));
        expect(inset(detail, '#detail-island')).to.be.greaterThan(0);

        const page = document.querySelector('networkle-namespace-detail-page');
        if (!(page instanceof HTMLElement) || page.shadowRoot === null) throw new Error('page required');
        const headerWrap = page.shadowRoot.querySelector('.header-wrap');
        const scroll = page.shadowRoot.querySelector('.scroll');
        if (!(headerWrap instanceof HTMLElement) || !(scroll instanceof HTMLElement)) throw new Error('layout required');
        expect(getComputedStyle(headerWrap).paddingLeft).to.equal('0px');
        expect(getComputedStyle(scroll).paddingLeft).to.equal('0px');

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
