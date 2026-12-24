/**
 * Создание сущности NETWORKLE не добавляет второе поле поверх отступа острова.
 */

import { expectRecordNavigation } from './record-navigation.js';
import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { headerTitle, inset } from '../helpers/page-header.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import networkleEn from '../../../../core/i18n/translations/en/networkle.json' with { type: 'json' };
import {
    entitiesResource,
    entityCardOp,
    entityUpdateOp,
    entitySearchOp,
    entityCreateForm,
    entityEditForm,
} from '../../../../apps/networkle/ui/events/resources/entities.resource.js';
import { entityTypesResource } from '../../../../apps/networkle/ui/events/resources/entity-types.resource.js';
import { relationshipsResource } from '../../../../apps/networkle/ui/events/resources/relationships.resource.js';
import { relationshipTypesResource } from '../../../../apps/networkle/ui/events/resources/relationship-types.resource.js';
import {
    attachmentsListOp,
    attachmentUploadOp,
    attachmentDeleteOp,
} from '../../../../apps/networkle/ui/events/resources/attachments.resource.js';
import { grantsListOp } from '../../../../apps/networkle/ui/events/resources/grants.resource.js';
import { relatedEntitiesOp } from '../../../../apps/networkle/ui/events/resources/graph.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/networkle/ui/pages/entity-create-page.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/networkle-entity-create-inset.png';
const TITLE = 'New entity';
const realRequest = platformWs.request;

describe('networkle entity create inset', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        platformWs.request = () => Promise.resolve({ items: [], total: 0, limit: 200, offset: 0 });
        await bootstrapLocalizedTestBus('networkle', {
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
        }, 'en');
        await ensureTokensLoaded();
        await setViewport({ width: 1500, height: 800 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    async function openCreator() {
        const request = platformWs.request;
        const items = ['note', 'person', 'project'].map(type => ({
            type_id: type, list_entity_type: type, namespace: 'default', icon: type === 'person' ? 'user' : 'file-text',
            name: type.charAt(0).toUpperCase() + type.slice(1), required_fields: {}, optional_fields: {},
        }));
        platformWs.request = opts => opts.type === 'networkle/entity_types/list_requested'
            ? Promise.resolve({ items, total: items.length, limit: 200, offset: 0 })
            : request(opts);
        const page = await fixture<TestEl>(html`<networkle-entity-create-page style="height:100dvh"></networkle-entity-create-page>`);
        const header = shadow(page);
        const card = shadow(qs(header, 'networkle-entity-card'));
        await waitUntil(() => card.querySelectorAll('platform-picker-card').length === items.length);
        const pick = (title: string) => {
            const row = Array.from(card.querySelectorAll('platform-picker-card')).find(el => el instanceof HTMLElement && el.title === title);
            if (!(row instanceof HTMLElement)) throw new Error('Missing type ' + title);
            qs(shadow(row), 'button').click();
        };
        return { header, card, pick };
    }

    it('opens the notebook composer directly for the note type', async () => {
        const { header, pick } = await openCreator();
        expect(header.querySelector('platform-button[icon="check"]')).to.equal(null);
        expectRecordNavigation(() => pick('Note'), 'note', 'new');
    });

    it('keeps entered text if switching to the note composer is cancelled', async () => {
        await setViewport({ width: 390, height: 780 });
        const { card, pick } = await openCreator();
        pick('Person');
        const field = '.edit-name-status-row platform-field';
        await waitUntil(() => card.querySelector(field));
        qs(card, field).dispatchEvent(new CustomEvent('change', { detail: { value: 'Ada' } }));
        qs(shadow(qs(card, '.edit-fields-heading-row platform-button')), 'button').click();
        await waitUntil(() => card.querySelector('platform-picker-card'));
        pick('Note');
        const dialog = () => document.querySelector('platform-confirm-modal')?.shadowRoot;
        await waitUntil(() => dialog()?.querySelector('.btn-secondary'));
        const cancel = dialog()?.querySelector<HTMLButtonElement>('.btn-secondary');
        if (!cancel) throw new Error('Cancel button required');
        cancel.click();
        await waitUntil(() => card.querySelector(field));
        expect(qs(card, field).value).to.equal('Ada');
        expect(qs(card, '.edit-fields-heading').textContent?.trim()).to.equal('Person');
    });

    it('focuses the name, retains shared fields on type change and saves once with the keyboard', async () => {
        await setViewport({ width: 390, height: 780 });
        const { header, card, pick } = await openCreator();
        const name = () => qs(card, '.edit-name-status-row platform-field');
        pick('Person');
        await waitUntil(() => card.querySelector('.edit-name-status-row') && card.activeElement === name(), 'focus after type selection');
        name().dispatchEvent(new CustomEvent('change', { detail: { value: 'Studio' } }));
        await waitUntil(() => !qs(header, 'platform-button[icon="check"]').disabled);
        const change = qs(card, '.edit-fields-heading-row platform-button');
        expect(change.textContent?.trim()).to.equal(networkleEn.entity_modal.change_type);
        qs(shadow(change), 'button').click();
        await waitUntil(() => card.querySelector('platform-picker-card'));
        pick('Project');
        await waitUntil(() => card.querySelector('.edit-fields-heading')?.textContent?.trim() === 'Project');
        expect(name().value).to.equal('Studio');
        await executeServerCommand('review-screenshot', { path: '/tmp/networkle-create-switch-390.png' });
        const requests: unknown[] = [];
        const request = platformWs.request;
        platformWs.request = async opts => {
            if (opts.type !== 'networkle/entities/create_requested') return request(opts);
            requests.push(opts.payload);
            return { entity_id: 'p1', entity_type: 'project', name: 'Studio' };
        };
        const key = (repeat: boolean) => name().dispatchEvent(new KeyboardEvent('keydown', {
            key: 'Enter', ctrlKey: true, repeat, bubbles: true, composed: true, cancelable: true,
        }));
        expect(key(true)).to.equal(false);
        expect(requests).to.have.length(0);
        expect(key(false)).to.equal(false);
        await waitUntil(() => requests.length > 0);
        expect(requests).to.have.length(1);
        expect(requests[0]).to.deep.include({ entity_type: 'project', name: 'Studio' });
    });

    it('keeps the creation header aligned with the reference island', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island id="ref" style="display:block;width:480px;height:220px;">
                    <page-header id="ref-header" title=${TITLE} subtitle="Остров"></page-header>
                </platform-island>
                <platform-island id="create-island" style="display:block;width:720px;height:420px;">
                    <networkle-entity-create-page style="display:block;height:100%;"></networkle-entity-create-page>
                </platform-island>
            </div>
        `);
        await waitUntil(
            () => headerTitle('#ref-header')?.textContent === TITLE
                && headerTitle('networkle-entity-create-page')?.textContent === TITLE,
            'entity create ready',
            { timeout: 4000 },
        );
        const reference = headerTitle('#ref-header');
        const create = headerTitle('networkle-entity-create-page');
        if (reference === null || create === null) throw new Error('titles required');
        expect(inset(create, '#create-island')).to.equal(inset(reference, '#ref'));
        expect(inset(create, '#create-island')).to.be.greaterThan(0);

        const page = document.querySelector('networkle-entity-create-page');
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
