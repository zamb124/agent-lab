/**
 * Связанные карточки: выключенное снятие связи на общей непрозрачности,
 * открытие, уверенность, пустой список и битая строка.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import networkleRu from '../../../../core/i18n/translations/ru/networkle.json' with { type: 'json' };
import '@platform/lib/components/layout/platform-island.js';
import '../../../../apps/networkle/ui/components/networkle-related-neighbor-rows.js';

const SHOT = '/tmp/related-neighbor-remove-opacity.png';

const TYPE_ROWS = [
    { type_id: 'organization', icon: 'building', namespace: 'networkle' },
    { type_id: 'person', icon: 'user', namespace: 'networkle' },
];

const ROWS = [
    {
        relationshipId: 'rel-yard',
        otherId: 'org-1',
        relationshipTypeLabel: 'Поставщик',
        directionText: 'Исходящая →',
        confidencePercent: 72,
        removeDisabled: false,
        otherEntity: {
            entity_id: 'org-1',
            entity_type: 'organization',
            name: 'Северная верфь',
            entity_subtype: 'Судостроение',
            namespace: 'networkle',
        },
    },
    {
        relationshipId: 'rel-anna',
        otherId: 'person-1',
        relationshipTypeLabel: 'Контакт',
        directionText: '← Входящая',
        scorePercent: 40,
        removeDisabled: true,
        otherEntity: {
            entity_id: 'person-1',
            entity_type: 'person',
            name: 'Анна Крылова',
            entity_subtype: 'Сотрудник',
            namespace: 'networkle',
            semantic_text_index_status: 'absent',
        },
    },
];

type RowsEl = HTMLElement & {
    rows: unknown;
    showRemove: boolean;
    updateComplete: Promise<boolean>;
};

function seedNetworkle(): void {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.ru;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'ru', bundle: { ...previous, networkle: networkleRu } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'ru', default_namespace: 'networkle' },
        { source: 'system' },
    );
}

function isRows(el: Element): el is RowsEl {
    return el instanceof HTMLElement
        && 'rows' in el
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function rowsEl(name: string): RowsEl {
    const el = document.querySelector(`networkle-related-neighbor-rows[data-name="${name}"]`);
    if (el === null || !isRows(el) || el.shadowRoot === null) throw new Error(`neighbor rows ${name} required`);
    return el;
}

function removeButton(root: RowsEl, title: string): HTMLButtonElement {
    const found = [...shadow(root).querySelectorAll('button.neighbor-remove')].find((node) => {
        return node instanceof HTMLButtonElement && node.getAttribute('title') === title;
    });
    if (!(found instanceof HTMLButtonElement)) throw new Error(`remove ${title} required`);
    return found;
}

describe('related neighbor remove opacity', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('networkle');
        bootstrapTestBus();
        seedNetworkle();
        await ensureTokensLoaded();
        await setViewport({ width: 900, height: 860 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('выключенное снятие связи берёт общую непрозрачность и не снимает', async () => {
        const opened: string[] = [];
        const removed: string[] = [];
        await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
                <platform-island data-shot="neighbors" style="display:block;width:480px;">
                    <networkle-related-neighbor-rows
                        data-name="live"
                        show-remove
                        .rows=${ROWS}
                        .entityTypeRows=${TYPE_ROWS}
                        @entity-open=${(event: Event) => {
                            if (!(event instanceof CustomEvent)) throw new Error('open event required');
                            const detail: unknown = event.detail;
                            if (typeof detail !== 'object' || detail === null || !('entityId' in detail) || typeof detail.entityId !== 'string') {
                                throw new Error('open id required');
                            }
                            opened.push(detail.entityId);
                        }}
                        @relationship-remove=${(event: Event) => {
                            if (!(event instanceof CustomEvent)) throw new Error('remove event required');
                            const detail: unknown = event.detail;
                            if (typeof detail !== 'object' || detail === null || !('relationshipId' in detail) || typeof detail.relationshipId !== 'string') {
                                throw new Error('remove id required');
                            }
                            removed.push(detail.relationshipId);
                        }}
                    ></networkle-related-neighbor-rows>
                </platform-island>
                <div style="position:absolute;left:-999px;top:0;width:360px;">
                    <networkle-related-neighbor-rows data-name="empty" empty-text="Нет связей" .rows=${[]}></networkle-related-neighbor-rows>
                    <networkle-related-neighbor-rows
                        data-name="hidden"
                        .rows=${ROWS}
                        .entityTypeRows=${TYPE_ROWS}
                    ></networkle-related-neighbor-rows>
                    <networkle-related-neighbor-rows
                        data-name="clamped"
                        show-remove
                        .entityTypeRows=${TYPE_ROWS}
                        .rows=${[{
                            relationshipId: 'rel-clamp',
                            otherId: 'org-2',
                            relationshipTypeLabel: 'Партнёр',
                            directionText: 'Исходящая →',
                            confidencePercent: 150,
                            scorePercent: 0,
                            otherEntity: { entity_id: 'org-2', entity_type: 'organization', name: 'Док', namespace: 'networkle' },
                        }]}
                    ></networkle-related-neighbor-rows>
                </div>
            </div>
        `);

        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('remove opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        const live = rowsEl('live');
        await elementUpdated(live);
        seedNetworkle();
        await waitUntil(() => {
            const button = shadow(live).querySelector('button.neighbor-remove');
            return button instanceof HTMLButtonElement && button.getAttribute('title') === 'Удалить связь';
        }, 'neighbor copy', { timeout: 3000 });

        const island = document.querySelector('platform-island[data-shot="neighbors"]');
        if (!(island instanceof HTMLElement) || island.shadowRoot === null) throw new Error('neighbor island required');
        const content = island.shadowRoot.querySelector('.island-content');
        if (!(content instanceof HTMLElement)) throw new Error('island content required');
        expect(getComputedStyle(content).paddingTop).to.equal('22.5px');
        expect(getComputedStyle(content).paddingLeft).to.equal('22.5px');
        const box = island.getBoundingClientRect();
        if (box.width < 280 || box.height < 120 || box.top < 0 || box.bottom > window.innerHeight) {
            throw new Error(`neighbor clip ${box.x},${box.y} ${box.width}x${box.height}`);
        }
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });

        const removes = [...shadow(live).querySelectorAll('button.neighbor-remove')];
        if (removes.length !== 2) throw new Error('two remove buttons required');
        const yardRemove = removes[0];
        const annaRemove = removes[1];
        if (!(yardRemove instanceof HTMLButtonElement) || !(annaRemove instanceof HTMLButtonElement)) {
            throw new Error('remove buttons required');
        }
        expect(yardRemove.disabled).to.equal(false);
        expect(getComputedStyle(yardRemove).opacity).to.equal('1');
        expect(annaRemove.disabled).to.equal(true);
        expect(getComputedStyle(annaRemove).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(annaRemove).cursor).to.equal('default');
        expect(yardRemove.getAttribute('title')).to.equal('Удалить связь');
        expect(annaRemove.getAttribute('title')).to.equal('Удалить связь');
        const yardIcon = yardRemove.querySelector('platform-icon');
        if (!(yardIcon instanceof HTMLElement)) throw new Error('remove icon required');
        expect(yardIcon.getAttribute('name')).to.equal('trash');

        const names = [...shadow(live).querySelectorAll('.related-name')].map((node) => {
            if (!(node instanceof HTMLElement) || node.textContent === null) throw new Error('neighbor name required');
            return node.textContent.trim();
        });
        expect(names).to.deep.equal(['Северная верфь', 'Анна Крылова']);
        const cards = [...shadow(live).querySelectorAll('button.related-card')];
        if (!(cards[0] instanceof HTMLElement) || !(cards[1] instanceof HTMLElement)) throw new Error('neighbor cards required');
        expect(cards[0].classList.contains('tone-yellow')).to.equal(true);
        expect(cards[1].classList.contains('tone-violet')).to.equal(true);
        expect(getComputedStyle(cards[0]).paddingTop).to.equal('12px');
        const confidence = shadow(live).querySelector('.neighbor-metric [data-tone="success"]');
        const score = shadow(live).querySelector('.neighbor-metric [role="meter"]:not([data-tone])');
        if (!(confidence instanceof HTMLElement) || !(score instanceof HTMLElement)) throw new Error('neighbor meters required');
        expect(score.getBoundingClientRect().right).to.equal(confidence.getBoundingClientRect().right);
        expect(score.getBoundingClientRect().width).to.equal(confidence.getBoundingClientRect().width);
        for (const meter of [confidence, score]) {
            expect(getComputedStyle(meter).height).to.equal('6px');
            expect(meter.getAttribute('aria-hidden')).to.equal('true');
            const fill = meter.firstElementChild;
            if (!(fill instanceof HTMLElement)) throw new Error('meter fill required');
            expect(getComputedStyle(fill).borderRadius).to.equal(getComputedStyle(meter).borderRadius);
        }
        expect(confidence.getAttribute('aria-valuenow')).to.equal('72');
        expect(score.getAttribute('aria-valuenow')).to.equal('40');
        const index = shadow(live).querySelector('.semantic-index-icon--absent');
        if (!(index instanceof HTMLElement)) throw new Error('absent index required');
        expect(index.getAttribute('title')).to.equal('Текст не проиндексирован для семантического поиска.');
        expect(index.getBoundingClientRect().width).to.equal(32);
        const title = cards[1].querySelector('.related-name');
        if (!(title instanceof HTMLElement)) throw new Error('neighbor heading required');
        expect(title.getBoundingClientRect().right).to.be.lessThan(index.getBoundingClientRect().left);
        const removeBox = annaRemove.getBoundingClientRect();
        const indexBox = index.getBoundingClientRect();
        expect(indexBox.top + indexBox.height / 2).to.equal(removeBox.top + removeBox.height / 2);
        expect(getComputedStyle(index).borderRadius).to.equal('12px');
        expect(getComputedStyle(index).opacity).to.equal('0.85');

        annaRemove.click();
        expect(removed).to.deep.equal([]);
        expect(opened).to.deep.equal([]);

        yardRemove.click();
        expect(removed).to.deep.equal(['rel-yard']);
        expect(opened).to.deep.equal([]);

        cards[1].click();
        expect(opened).to.deep.equal(['person-1']);

        const empty = rowsEl('empty');
        const emptyNode = shadow(empty).querySelector('.related-empty');
        if (!(emptyNode instanceof HTMLElement) || emptyNode.textContent === null) throw new Error('empty neighbors required');
        expect(emptyNode.textContent.trim()).to.equal('Нет связей');
        expect(shadow(empty).querySelector('button.neighbor-remove')).to.equal(null);

        const hidden = rowsEl('hidden');
        expect(hidden.showRemove).to.equal(false);
        expect(shadow(hidden).querySelector('button.neighbor-remove')).to.equal(null);
        expect(shadow(hidden).querySelectorAll('button.related-card').length).to.equal(2);

        const clampedFill = shadow(rowsEl('clamped')).querySelector('.neighbor-metric [data-tone="success"]');
        const zeroScore = shadow(rowsEl('clamped')).querySelector('.neighbor-metric [role="meter"]:not([data-tone])');
        if (!(clampedFill instanceof HTMLElement) || !(zeroScore instanceof HTMLElement)) throw new Error('clamped meters required');
        expect(clampedFill.getAttribute('aria-valuenow')).to.equal('100');
        expect(zeroScore.getAttribute('aria-valuenow')).to.equal('0');
    });

    it('строка без идентификатора связи падает', async () => {
        const bad = document.createElement('networkle-related-neighbor-rows');
        document.body.appendChild(bad);
        if (!isRows(bad)) {
            bad.remove();
            throw new Error('neighbor rows required');
        }
        bad.rows = [{ otherId: 'org-1' }];
        let thrown: unknown = null;
        try {
            await bad.updateComplete;
        } catch (error) {
            thrown = error;
        }
        bad.remove();
        if (!(thrown instanceof Error) || !thrown.message.includes('relationshipId')) {
            throw new Error('missing relationship id must throw');
        }
    });
});
