/**
 * Smoke: NetworkleEntityCard — create и edit: верстка, статусы из entities.status, score у связи.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, aTimeout } from '../helpers/render.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { getPlatformBus } from '@platform/lib/events/index.js';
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
import { ensureTokensLoaded, q, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';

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

describe('networkle-entity-card', () => {
    beforeEach(async () => {
        await bootstrapLocalizedTestBus('networkle', { factories: FACTORIES });
    });
    afterEach(() => {
        qsa(document, 'networkle-entity-card').forEach((el) => el.remove());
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
        const scroll = qs(root, '.scroll');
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

    for (const surface of ['page', 'sidebar']) {
        it(`keeps index status on the left edge of the type icon without moving the name field (${surface})`, async () => {
            await ensureTokensLoaded();
            const entity = { entity_id: 'e1', entity_type: 'contact', name: 'Ada', status: 'active' };
            const card = await fixture<TestEl>(html`
                <networkle-entity-card panel-mode="edit" entity-id="e1" surface=${surface} compact-stack
                    .cardBundle=${{ entity }}></networkle-entity-card>
            `);
            const root = shadow(card);
            const nameTop = () => qs(root, '.edit-name-status-row, .title-field').getBoundingClientRect().top;
            const top = nameTop();
            for (const [status, tip] of [
                ['pending_embedding', networkleRu.entity_card.semantic_text_index_pending_tooltip],
                ['absent', networkleRu.entity_card.semantic_text_index_absent_tooltip],
            ]) {
                card.cardBundle = { entity: { ...entity, semantic_text_index_status: status } };
                await elementUpdated(card);
                const mark = qs(root, '.type-mark, .type-icon');
                const badge = qs(mark, '[role="status"]');
                expect(badge.title).to.equal(tip);
                expect(badge.getAttribute('aria-label')).to.equal(tip);
                const icon = mark.getBoundingClientRect();
                const bolt = badge.getBoundingClientRect();
                expect(bolt.left).to.be.at.least(card.getBoundingClientRect().left);
                expect(bolt.left).to.be.lessThan(icon.left);
                expect(bolt.right).to.be.greaterThan(icon.left);
                expect(bolt.bottom).to.be.greaterThan(icon.top);
                expect(nameTop()).to.equal(top);
            }
            card.cardBundle = { entity: { ...entity, semantic_text_index_status: 'ready' } };
            await elementUpdated(card);
            expect(q(root, 'platform-icon[name="zap"]')).to.equal(null);
            expect(nameTop()).to.equal(top);
        });
    }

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
        const statusField = qs(root, '.sheet-block platform-field[type="enum"]');
        expect(statusField, 'status platform-field').to.exist;
        const pfEnum = shadow(statusField) && qs(shadow(statusField), 'platform-field-enum');
        expect(pfEnum, 'platform-field-enum').to.exist;
        const enumInp = shadow(pfEnum) && qs(shadow(pfEnum), 'input.field-pill-enum-input');
        expect(enumInp, 'enum combobox inside platform-field').to.exist;
        enumInp.focus();
        await elementUpdated(pfEnum);
        const activeRow = qs(shadow(pfEnum), '[data-enum-value="active"]');
        expect(activeRow, 'status enum row active').to.exist;
        expect(activeRow.textContent).to.include(networkleRu.entities.status.active);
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
        const neighborRows = qs(root, 'networkle-related-neighbor-rows');
        expect(neighborRows, 'neighbor rows host').to.exist;
        const nrRoot = shadow(neighborRows);
        expect(nrRoot, 'neighbor rows shadow').to.exist;
        const scoreEl = qs(nrRoot, '.neighbor-metric [role="meter"]:not([data-tone])');
        expect(scoreEl, 'semantic match strength bar').to.exist;
    });
});
