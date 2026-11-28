/**
 * Создание сущности CRM не добавляет второе поле поверх отступа острова.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import crmEn from '../../../../core/i18n/translations/en/crm.json' with { type: 'json' };
import {
    entitiesResource,
    entityCardOp,
    entityUpdateOp,
    entitySearchOp,
    entityCreateForm,
    entityEditForm,
} from '../../../../apps/crm/ui/events/resources/entities.resource.js';
import { entityTypesResource } from '../../../../apps/crm/ui/events/resources/entity-types.resource.js';
import { relationshipsResource } from '../../../../apps/crm/ui/events/resources/relationships.resource.js';
import { relationshipTypesResource } from '../../../../apps/crm/ui/events/resources/relationship-types.resource.js';
import {
    attachmentsListOp,
    attachmentUploadOp,
    attachmentDeleteOp,
} from '../../../../apps/crm/ui/events/resources/attachments.resource.js';
import { grantsListOp } from '../../../../apps/crm/ui/events/resources/grants.resource.js';
import { relatedEntitiesOp } from '../../../../apps/crm/ui/events/resources/graph.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/crm/ui/pages/entity-create-page.js';
import { type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/crm-entity-create-inset.png';
const TITLE = 'New entity';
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

describe('crm entity create inset', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('crm');
        platformWs.request = () => Promise.resolve({ items: [], total: 0, limit: 200, offset: 0 });
        bootstrapTestBus({
            factories: [
                entitiesResource,
                entityCardOp,
                entityUpdateOp,
                entitySearchOp,
                entityCreateForm,
                entityEditForm,
                entityTypesResource,
                relationshipsResource,
                relationshipTypesResource,
                attachmentsListOp,
                attachmentUploadOp,
                attachmentDeleteOp,
                grantsListOp,
                relatedEntitiesOp,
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

    it('новая сущность начинается с того же края, что и заголовок острова', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island id="ref" style="display:block;width:480px;height:220px;">
                    <page-header id="ref-header" title=${TITLE} subtitle="Остров"></page-header>
                </platform-island>
                <platform-island id="create-island" style="display:block;width:720px;height:420px;">
                    <crm-entity-create-page style="display:block;height:100%;"></crm-entity-create-page>
                </platform-island>
            </div>
        `);
        seedCrm();
        await waitUntil(
            () => headerTitle('#ref-header')?.textContent === TITLE
                && headerTitle('crm-entity-create-page')?.textContent === TITLE,
            'entity create ready',
            { timeout: 4000 },
        );
        const reference = headerTitle('#ref-header');
        const create = headerTitle('crm-entity-create-page');
        if (reference === null || create === null) throw new Error('titles required');
        expect(inset(create, '#create-island')).to.equal(inset(reference, '#ref'));
        expect(inset(create, '#create-island')).to.be.greaterThan(0);

        const page = document.querySelector('crm-entity-create-page');
        if (!(page instanceof HTMLElement) || page.shadowRoot === null) throw new Error('page required');
        const headerWrap = page.shadowRoot.querySelector('.header-wrap');
        if (!(headerWrap instanceof HTMLElement)) throw new Error('header required');
        expect(getComputedStyle(headerWrap).paddingLeft).to.equal('0px');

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
