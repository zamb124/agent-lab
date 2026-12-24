/**
 * Smoke: NetworkleEntityCard — create и edit: верстка, статусы из entities.status, score у связи.
 */

import type { SliceDef } from '@platform/lib/events/reducers/index.js';
import { fixture, fixtureCleanup, html, expect, elementUpdated, aTimeout } from '../helpers/render.js';
import { resetPlatformState } from '../helpers/reset.js';
import {
    bootstrapPlatformBus,
    registerFactory,
    getPlatformBus,
    CoreEvents,
} from '@platform/lib/events/index.js';
import {
    entitiesResource,
    entityCardOp,
    entityUpdateOp,
    entityCreateForm,
    entityEditForm,
    entitySearchOp,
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
import networkleRu from '../../../../core/i18n/translations/ru/networkle.json' with { type: 'json' };
import '../../../../apps/networkle/ui/components/entity-card.js';
import {q, qs, qsa, shadow, type TestEl} from '../helpers/dom.js';

const FACTORIES = [
    entitiesResource,
    entityCardOp,
    entityUpdateOp,
    entityCreateForm,
    entityEditForm,
    entitySearchOp,
    entityTypesResource,
    relationshipsResource,
    relationshipTypesResource,
    attachmentsListOp,
    attachmentUploadOp,
    attachmentDeleteOp,
    grantsListOp,
    relatedEntitiesOp,
];

function setupNetworkleBus() {
    const slices: Record<string, SliceDef> = {};
    const effects: any[] = [];
    for (const f of FACTORIES) {
        registerFactory(f);
        slices[f.sliceKey] = f.slice;
        effects.push(f.effect);
    }
    return bootstrapPlatformBus({
        baseUrl: '',
        routes: [],
        slices,
        effects,
    });
}

function seedNetworkleTranslations() {
    const bus = getPlatformBus();
    const state = bus.getState().i18n;
    const prevRu = state.translations.ru;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        {
            locale: 'ru',
            bundle: {
                ...prevRu,
                networkle: networkleRu,
            },
        },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'ru', default_namespace: null },
        { source: 'system' },
    );
}

describe('networkle-entity-card', () => {
    beforeEach(() => {
        resetPlatformState();
        setupNetworkleBus();
        seedNetworkleTranslations();
    });
    afterEach(() => {
        qsa(document!, 'networkle-entity-card').forEach((el) => el.remove());
        fixtureCleanup();
    });

    it('panel-mode=create рендерит область выбора типа', async () => {
        const el = await fixture<TestEl>(html`
            <networkle-entity-card panel-mode="create"></networkle-entity-card>
        `);
        await elementUpdated(el);
        await aTimeout(0);
        const root = shadow(el);
        expect(root, 'shadowRoot').to.exist;
        const scroll = qs(root!, '.scroll');
        expect(scroll, 'main scroll area').to.exist;
    });

    it('preserves the focused draft on refresh, adopts untouched fields and isolates a different entity', async () => {
        const entity = { entity_id: 'e1', entity_type: 'contact', name: 'Ada', namespace: 'ns', description: 'Old' };
        const el = await fixture<TestEl>(html`
            <networkle-entity-card panel-mode="edit" entity-id="e1" layout-variant="detailSummary"
                .cardBundle=${{ entity }}></networkle-entity-card>
        `);
        const input = qs(shadow(el), '.title-field');
        input.focus();
        input.value = 'Ada Lovelace';
        input.setSelectionRange(3, 5);
        input.dispatchEvent(new Event('input', { bubbles: true }));
        el.cardBundle = { entity: { ...entity, name: 'Remote', description: 'Updated' } };
        await elementUpdated(el);
        const draft = () => entityEditForm.selectors.slice(getPlatformBus().getState()).draft;
        expect(draft()).to.deep.include({ name: 'Ada Lovelace', description: 'Updated' });
        expect(shadow(el).activeElement).to.equal(input);
        expect(input.selectionStart).to.equal(3);
        expect(input.selectionEnd).to.equal(5);
        input.value = '';
        input.dispatchEvent(new Event('input', { bubbles: true }));
        el.cardBundle = { entity, attachments: [] };
        await elementUpdated(el);
        expect(draft().name).to.equal('');
        expect(entityEditForm.selectors.slice(getPlatformBus().getState()).errors.name).to.exist;
        el.entityId = 'e2';
        await elementUpdated(el);
        expect(q(shadow(el), '.title-field')).to.equal(null);
        el.cardBundle = { entity: { ...entity, entity_id: 'e2', name: 'Grace' } };
        await elementUpdated(el);
        expect(draft()).to.deep.include({ entity_id: 'e2', name: 'Grace' });
        expect(qs(shadow(el), '.title-field').value).to.equal('Grace');
    });

    it('keeps unsaved fields and focus when refreshing files in the full card', async () => {
        const entity = { entity_id: 'e1', entity_type: 'contact', name: 'Alex', status: 'active' };
        const attachments = [{ document_id: 'file', filename: 'Plan.pdf', content_type: 'application/pdf' }];
        const card = await fixture<TestEl>(html`
            <networkle-entity-card panel-mode="edit" entity-id="e1" layout-variant="full" surface="page"
                .cardBundle=${{ entity, attachments }}></networkle-entity-card>
        `);
        const root = shadow(card);
        const field = qs(root, 'platform-field[type="string"]');
        const name = qs(shadow(qs(shadow(field), 'platform-field-string')), 'input');
        name.focus();
        name.value = 'Alexandra';
        name.dispatchEvent(new Event('input', { bubbles: true }));
        expect(qs(root, '.field-pill-file-ref-open').textContent).to.contain('Plan.pdf');
        card.cardBundle = { entity, attachments: [{ document_id: 'gone', status: 'missing', filename: 'missing' }] };
        await elementUpdated(card);
        expect(root.activeElement).to.equal(field);
        expect(entityEditForm.selectors.slice(getPlatformBus().getState()).draft.name).to.equal('Alexandra');
        const unavailable = qs(root, '.field-pill-file-ref-open');
        expect(unavailable.disabled).to.equal(true);
        expect(unavailable.textContent).to.contain('Файл недоступен');
    });

    it('lets the detail page own the card request and waits for the matching bundle', async () => {
        let requests = 0;
        const stop = getPlatformBus().subscribeType(entityCardOp.events.REQUESTED, () => { requests++; });
        try {
            const el = await fixture<TestEl>(html`
                <networkle-entity-card panel-mode="edit" surface="page" entity-id="e2"></networkle-entity-card>
            `);
            expect(requests).to.equal(0);
            el.cardBundle = { entity: { entity_id: 'e1', entity_type: 'contact', name: 'Old' } };
            await elementUpdated(el);
            expect(entityEditForm.selectors.slice(getPlatformBus().getState()).draft.name).not.to.equal('Old');
            el.cardBundle = { entity: { entity_id: 'e2', entity_type: 'contact', name: 'New' } };
            await elementUpdated(el);
            expect(entityEditForm.selectors.slice(getPlatformBus().getState()).draft.name).to.equal('New');
        } finally {
            stop();
        }
    });

    it('panel-mode=edit с cardBundle: статусы переведены, без ключа entity_modal.status_', async () => {
        const bundle = {
            entity: {
                entity_id: 'e_test_1',
                name: 'Entity A',
                description: '',
                status: 'active',
                namespace: 'ns',
                entity_type: 'note',
                entity_subtype: '',
                attributes: {},
                tags: [],
            },
            relationships: [],
            related_entities: [],
            attachments: [],
        };
        const el = await fixture<TestEl>(html`
            <networkle-entity-card
                panel-mode="edit"
                entity-id="e_test_1"
                layout-variant="detailSummary"
                .cardBundle=${bundle}
            ></networkle-entity-card>
        `);
        await elementUpdated(el);
        await aTimeout(0);
        const root = shadow(el);
        const text = (root && root.textContent) ? root.textContent : '';
        expect(text.includes('entity_modal.status_')).to.equal(false);
        const statusRow = q(root!, '.edit-name-status-row');
        const sheetStatus = qs(root!, '.sheet-block platform-field[type="enum"]');
        const statusField = (statusRow && qs(statusRow!, 'platform-field[type="enum"]')) || sheetStatus;
        expect(statusField, 'status platform-field').to.exist;
        const pfEnum = shadow(statusField) && qs(shadow(statusField), 'platform-field-enum');
        expect(pfEnum, 'platform-field-enum').to.exist;
        const enumInp = shadow(pfEnum) && qs(shadow(pfEnum), 'input.field-pill-enum-input');
        expect(enumInp, 'enum combobox inside platform-field').to.exist;
        enumInp.focus();
        await elementUpdated(pfEnum);
        const activeRow = qs(shadow(pfEnum), '[data-enum-value="active"]');
        expect(activeRow, 'status enum row active').to.exist;
        expect((activeRow.textContent || '').includes('Актив')).to.equal(true);
    });

    it('panel-mode=edit: связь с score показывает полосу силы связи', async () => {
        const bundle = {
            entity: {
                entity_id: 'e_main',
                name: 'Main',
                description: '',
                status: 'active',
                namespace: 'ns',
                entity_type: 'note',
                entity_subtype: '',
                attributes: {},
                tags: [],
            },
            relationships: [
                {
                    relationship_id: 'r1',
                    source_entity_id: 'e_main',
                    target_entity_id: 'e_other',
                    relationship_type: 'mentions',
                },
            ],
            related_entities: [
                {
                    entity_id: 'e_other',
                    name: 'Other',
                    entity_type: 'contact',
                    score: 0.73,
                },
            ],
            attachments: [],
        };
        const el = await fixture<TestEl>(html`
            <networkle-entity-card
                panel-mode="edit"
                entity-id="e_main"
                layout-variant="full"
                .cardBundle=${bundle}
            ></networkle-entity-card>
        `);
        await elementUpdated(el);
        await aTimeout(0);
        const root = shadow(el);
        const neighborRows = qs(root!, 'networkle-related-neighbor-rows');
        expect(neighborRows, 'neighbor rows host').to.exist;
        const nrRoot = shadow(neighborRows);
        expect(nrRoot, 'neighbor rows shadow').to.exist;
        const scoreEl = qs(nrRoot!, '.neighbor-strength-fill');
        expect(scoreEl, 'semantic match strength bar').to.exist;
    });
});
