/**
 * Observation из памяти агента — обычная карточка сущности NetWorkle.
 *
 * Глазами обычного пользователя: наблюдение, которое агент записал в свою
 * память, открывается той же карточкой, что любая сущность графа — заголовок
 * человеческим языком, текст, обоснование уверенности, а в разделе «Relationships»
 * видны понятные связи с живыми карточками соседних сущностей: какое прежнее
 * убеждение это наблюдение заменяет (Supersedes) и какой конкретный факт его
 * подтверждает (Supports). Никакого отдельного «экрана памяти» нет — человек
 * и агент работают с одной и той же карточкой NetWorkle.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import networkleEn from '../../../../core/i18n/translations/en/networkle.json' with { type: 'json' };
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
import '../../../../apps/networkle/ui/components/entity-card.js';
import { ensureTokensLoaded, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/networkle-entity-card-observation-evidence.png';
const realRequest = platformWs.request;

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

function seedNetworkle(): void {
    const bus = getPlatformBus();
    const prevEn = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...prevEn, networkle: networkleEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'networkle' },
        { source: 'system' },
    );
}

const updatePayloads: Array<Record<string, unknown>> = [];

function memoryBundle() {
    return {
            entity: {
                entity_id: 'obs-new-1',
                name: 'Quarterly target moved to 420 units',
                description: 'Confirmed in two consecutive ops syncs: client expanded the quarterly commitment from 380 to 420 units.',
                status: 'active',
                namespace: 'agent-brain',
                entity_type: 'observation',
                entity_subtype: '',
                attributes: {
                    confidence_note: 'Supported by the signed expansion letter of intent.',
                },
                tags: ['q4-plan'],
            },
            relationships: [
                {
                    relationship_id: 'r-sup',
                    source_entity_id: 'obs-new-1',
                    target_entity_id: 'obs-old-1',
                    relationship_type: 'supersedes',
                    confidence: 0.95,
                },
                {
                    relationship_id: 'r-sup-fact',
                    source_entity_id: 'obs-new-1',
                    target_entity_id: 'fact-1',
                    relationship_type: 'supports',
                    confidence: 0.92,
                },
            ],
            related_entities: [
                {
                    entity_id: 'obs-old-1',
                    name: 'Quarterly target was 380 units',
                    entity_type: 'observation',
                    namespace: 'agent-brain',
                },
                {
                    entity_id: 'fact-1',
                    name: 'Client signed the expansion letter of intent',
                    entity_type: 'fact',
                    namespace: 'agent-brain',
                },
            ],
            attachments: [],
    };
}


describe('networkle entity card — observation evidence from agent memory', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('networkle');
        platformWs.request = (opts) => {
            if (opts.type === 'networkle/entity_types/list_requested') {
                return Promise.resolve({
                    items: [
                        {
                            type_id: 'observation',
                            list_entity_type: 'observation',
                            name: 'Observation',
                            icon: 'sparkle',
                            color: '#7c3aed',
                            namespace: 'agent-brain',
                            required_fields: {},
                            optional_fields: {
                                confidence_note: {
                                    type: 'text',
                                    label: 'Confidence rationale',
                                    description: 'Why this observation is current.',
                                },
                            },
                        },
                        {
                            type_id: 'fact',
                            list_entity_type: 'fact',
                            name: 'Fact',
                            icon: 'pin',
                            color: '#0f766e',
                            namespace: 'agent-brain',
                            required_fields: {},
                            optional_fields: {},
                        },
                    ],
                    total: 2,
                    limit: 200,
                    offset: 0,
                });
            }
            if (opts.type === 'networkle/relationship_types/list_requested') {
                return Promise.resolve({
                    items: [
                        { type_id: 'supersedes', name: 'Supersedes', icon: 'swap-horiz', is_directed: true },
                        { type_id: 'supports', name: 'Supports', icon: 'check-circle', is_directed: true },
                    ],
                    total: 2,
                    limit: 200,
                    offset: 0,
                });
            }
            if (opts.type === 'networkle/entities/update_requested') {
                updatePayloads.push((opts.payload ?? {}) as Record<string, unknown>);
                return Promise.resolve({ entity_id: 'obs-new-1', status: 'active' });
            }
            return Promise.resolve({ items: [], total: 0, limit: 100, offset: 0 });
        };
        updatePayloads.length = 0;
        bootstrapTestBus({ factories: FACTORIES });
        seedNetworkle();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 2400 });
        document.body.style.margin = '0';
        document.body.style.color = 'var(--text-primary)';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        qsa(document!, 'networkle-entity-card').forEach((el) => el.remove());
        fixtureCleanup();
    });

    it('карточка observation рендерит убеждение, заменяемое наблюдение и факт-доказательство человеческими именами', async () => {
const bundle = memoryBundle();
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);max-width:760px;">
                <networkle-entity-card
                    panel-mode="edit"
                    entity-id="obs-new-1"
                    layout-variant="full"
                    .cardBundle=${bundle}
                ></networkle-entity-card>
            </div>
        `);
        void stage;

        const card = document.querySelector('networkle-entity-card');
        if (!(card instanceof HTMLElement) || !card.shadowRoot) throw new Error('entity card required');
        await elementUpdated(card);

        await waitUntil(() => {
            seedNetworkle();
            const text = card.shadowRoot?.textContent ?? '';
            const neighborRows = qs(card.shadowRoot!, 'networkle-related-neighbor-rows');
            const nrText = neighborRows ? shadow(neighborRows)?.textContent ?? '' : '';
            return (
                !text.includes('entity_modal.')
                && nrText.includes('Supersedes')
                && nrText.includes('Supports')
            );
        }, 'entity card i18n and relationship types ready', { timeout: 6000 });

        const text = card.shadowRoot.textContent ?? '';
        expect(text.includes('entity_modal.')).to.equal(false);

        const neighborRows = qs(card.shadowRoot, 'networkle-related-neighbor-rows');
        expect(neighborRows, 'neighbor rows host').to.exist;
        const nrRoot = shadow(neighborRows);
        const nrText = nrRoot?.textContent ?? '';

        // Обе эпистемические связи видны человеческими названиями и ведут к живым карточкам
        expect(nrText).to.include('Supersedes');
        expect(nrText).to.include('Supports');
        expect(nrText).to.include('Quarterly target was 380 units');
        expect(nrText).to.include('Client signed the expansion letter of intent');

        // Иконки связанных типов (observation=sparkle, fact=pin) реально загрузили SVG
        await waitUntil(() => {
            const icons = [...(nrRoot?.querySelectorAll('.related-icon platform-icon') ?? [])];
            return icons.length >= 2 && icons.every((ic) => Boolean(ic.shadowRoot?.querySelector('svg')));
        }, 'neighbor type icons loaded', { timeout: 4000 });

        const box = card.getBoundingClientRect();
        expect(box.height).to.be.greaterThan(120);
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: Math.max(0, box.x - 12),
            y: Math.max(0, box.y - 12),
            width: Math.min(box.width + 24, 800),
            height: Math.min(box.height + 24, 2400),
        });
    });
    it('keeps edits after a refused save and sends one command per attempt', async () => {
        const accepted = platformWs.request;
        let refuse!: (error: Error) => void;
        let attempts = 0;
        platformWs.request = opts => {
            if (opts.type === 'networkle/entities/update_requested' && ++attempts === 1) {
                return new Promise((_, reject) => { refuse = reject; });
            }
            return accepted(opts);
        };
        const card = await fixture<TestEl>(html`
            <networkle-entity-card panel-mode="edit" entity-id="obs-new-1" .cardBundle=${memoryBundle()}></networkle-entity-card>
        `);
        const root = shadow(card);
        const name = qs(root, '.title-field');
        const save = qs(shadow(qs(root, '.footer-actions platform-button[variant="primary"]')), 'button');
        name.value = 'Confirmed amount';
        name.dispatchEvent(new Event('input', { bubbles: true }));
        await elementUpdated(card);
        let saved = 0;
        card.addEventListener('entity-saved', () => saved++);
        save.click();
        save.click();
        await waitUntil(() => save.disabled && attempts > 0, 'pending');
        expect(attempts).to.equal(1);
        expect(save.getAttribute('aria-busy')).to.equal('true');
        refuse(new WsTransportError('Access changed', 'forbidden'));
        await waitUntil(() => !save.disabled && root.querySelector('[role="alert"]'), 'retry available');
        expect(saved).to.equal(0);
        expect(name.value).to.equal('Confirmed amount');
        save.click();
        await waitUntil(() => saved === 1, 'save acknowledged');
        expect(attempts).to.equal(2);
        expect(updatePayloads[0]?.name).to.equal('Confirmed amount');
        expect(root.querySelector('[role="alert"]')).to.equal(null);
    });

    it('пользователь исправляет память обычным редактором карточки — update уходит штатной командой', async function () {
        this.timeout(15_000);
        const bundle = memoryBundle();
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);max-width:760px;">
                <networkle-entity-card
                    panel-mode="edit"
                    entity-id="obs-new-1"
                    layout-variant="full"
                    .cardBundle=${bundle}
                ></networkle-entity-card>
            </div>
        `);
        void stage;

        const card = document.querySelector('networkle-entity-card');
        if (!(card instanceof HTMLElement) || !card.shadowRoot) throw new Error('entity card required');
        await elementUpdated(card);

        // Редактор открылся — имя памяти редактируется обычным инлайн-полем карточки
        await waitUntil(() => {
            seedNetworkle();
            return card.shadowRoot!.querySelector('input.title-field') instanceof HTMLInputElement;
        }, 'edit fields rendered', { timeout: 8000 });

        // Пользователь уточняет формулировку убеждения — агент запомнил неточно
        const nameInput = card.shadowRoot!.querySelector('input.title-field');
        if (!(nameInput instanceof HTMLInputElement)) throw new Error('name input required');
        nameInput.value = 'Quarterly target confirmed at 430 units';
        nameInput.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
        await elementUpdated(card);

        // Пользователь сохраняет — кнопка Save обычной формы карточки
        const saveButton = card.shadowRoot!.querySelector('.footer-actions platform-button[variant="primary"]')?.shadowRoot?.querySelector('button');
        if (!(saveButton instanceof HTMLButtonElement)) throw new Error('save button required');
        saveButton.click();

        // Уходит ОБЫЧНАЯ команда обновления сущности NetWorkle — память правится
        // тем же редактором и тем же wire, что карточка клиента или сделки
        await waitUntil(() => updatePayloads.length > 0, 'entity update command emitted', { timeout: 8000 });
        const updatePayload = updatePayloads[0];
        if (updatePayload === undefined) throw new Error('update payload required');
        expect(updatePayload.entity_id).to.equal('obs-new-1');

        // Кадр редактора памяти — форма с исправленной формулировкой
        seedNetworkle();
        await new Promise((resolve) => setTimeout(resolve, 300));
        const box = card.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-entity-card-memory-edit.png',
            x: Math.max(0, box.x),
            y: Math.max(0, box.y),
            width: Math.min(box.width, 1100),
            height: Math.min(box.height, 1250),
        });
    });

});
