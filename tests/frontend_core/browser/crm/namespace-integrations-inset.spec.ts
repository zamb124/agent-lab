/**
 * Интеграции пространства не добавляют второе поле поверх отступа острова.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import crmEn from '../../../../core/i18n/translations/en/crm.json' with { type: 'json' };
import { namespacesResource } from '../../../../apps/crm/ui/events/resources/namespaces.resource.js';
import {
    namespaceIntegrationsListOp,
    namespaceIntegrationAuthorizeOp,
    namespaceIntegrationEntitiesSyncOp,
    namespaceIntegrationAutoSyncOp,
    namespaceIntegrationAutoNoteAiOp,
    namespaceIntegrationCustomFieldsSyncOp,
} from '../../../../apps/crm/ui/events/resources/namespace-integrations.resource.js';
import { taskGetOp } from '../../../../apps/crm/ui/events/resources/tasks.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/crm/ui/pages/namespace-integrations-page.js';
import { type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/crm-namespace-integrations-inset.png';
const TITLE = 'Integrations';
const NAMESPACE = 'docs';
const realRequest = platformWs.request;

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

function seedCrm() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, crm: crmEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'crm' },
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

describe('crm namespace integrations inset', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('crm');
        platformWs.request = (opts) => {
            if (opts.type === 'crm/namespace_integrations/list_requested') {
                return Promise.resolve({ items: [] });
            }
            return Promise.resolve({});
        };
        bootstrapTestBus({
            factories: [
                namespacesResource,
                namespaceIntegrationsListOp,
                namespaceIntegrationAuthorizeOp,
                namespaceIntegrationEntitiesSyncOp,
                namespaceIntegrationAutoSyncOp,
                namespaceIntegrationAutoNoteAiOp,
                namespaceIntegrationCustomFieldsSyncOp,
                taskGetOp,
            ],
        });
        seedCrm();
        await loadTokens();
        await setViewport({ width: 1500, height: 800 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('интеграции начинаются с того же края, что и заголовок острова', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island id="ref" style="display:block;width:420px;height:220px;">
                    <page-header id="ref-header" title=${TITLE} subtitle="Остров"></page-header>
                </platform-island>
                <platform-island id="integrations-island" style="display:block;width:640px;height:580px;">
                    <crm-namespace-integrations-page .itemId=${NAMESPACE} style="display:block;height:100%;"></crm-namespace-integrations-page>
                </platform-island>
            </div>
        `);
        seedCrm();
        getPlatformBus().dispatch(
            'crm/namespaces/list_loaded',
            { items: [{ name: NAMESPACE, description: '' }], total: 1 },
            { source: 'system' },
        );
        await waitUntil(
            () => headerTitle('#ref-header')?.textContent === TITLE
                && headerTitle('crm-namespace-integrations-page')?.textContent === TITLE
                && (document.querySelector('crm-namespace-integrations-page')?.shadowRoot?.textContent?.includes('AmoCRM') ?? false),
            'integrations ready',
            { timeout: 4000 },
        );
        const reference = headerTitle('#ref-header');
        const integrations = headerTitle('crm-namespace-integrations-page');
        if (reference === null || integrations === null) throw new Error('titles required');
        expect(inset(integrations, '#integrations-island')).to.equal(inset(reference, '#ref'));
        expect(inset(integrations, '#integrations-island')).to.be.greaterThan(0);

        const page = document.querySelector('crm-namespace-integrations-page');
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
