/**
 * Слияние сущностей: обмен сторон на общей непрозрачности, пока идёт объединение.
 * Без выбора в конфликте запуск не уходит. Две одинаковые записи окно не принимает.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import networkleRu from '../../../../core/i18n/translations/ru/networkle.json' with { type: 'json' };
import { entitiesResource, entityMergeOp } from '../../../../apps/networkle/ui/events/resources/entities.resource.js';
import { entityTypesResource } from '../../../../apps/networkle/ui/events/resources/entity-types.resource.js';
import '@platform/lib/components/platform-modal-stack.js';
import '../../../../apps/networkle/ui/modals/entity-merge-modal.js';

const READY_SHOT = '/tmp/entity-merge-ready.png';
const BUSY_SHOT = '/tmp/entity-merge-busy.png';
const realRequest = platformWs.request;

type MergeModal = HTMLElement & {
    entityIdA: string;
    entityIdB: string;
    _swapped: boolean;
    connectedCallback: () => void;
    updateComplete: Promise<boolean>;
};

function isMerge(el: Element): el is MergeModal {
    return el instanceof HTMLElement
        && 'entityIdA' in el
        && 'entityIdB' in el
        && '_swapped' in el
        && typeof el._swapped === 'boolean'
        && 'connectedCallback' in el
        && typeof el.connectedCallback === 'function'
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function modal(): MergeModal {
    const el = document.querySelector('networkle-entity-merge-modal');
    if (el === null || !isMerge(el)) throw new Error('entity merge required');
    return el;
}

function swapButton(root: MergeModal): HTMLButtonElement {
    const button = shadow(root).querySelector('button.swap-btn');
    if (!(button instanceof HTMLButtonElement)) throw new Error('swap button required');
    return button;
}

function submitButton(root: MergeModal): HTMLButtonElement {
    const found = [...shadow(root).querySelectorAll('button.btn-primary')].find((node) => node instanceof HTMLButtonElement);
    if (!(found instanceof HTMLButtonElement)) throw new Error('merge submit required');
    return found;
}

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

function entity(entityId: string, name: string) {
    return {
        entity_id: entityId,
        company_id: 'cmp-yard',
        namespace: 'shipyard_northern_production_department',
        entity_type: 'organization',
        entity_subtype: null,
        name,
        description: 'Корпус и палуба',
        status: 'active',
        attributes: {},
        tags: ['верфь'],
        attachment_ids: [],
        relevance: 1,
    };
}

async function shoot(el: HTMLElement, path: string): Promise<void> {
    const box = el.getBoundingClientRect();
    const height = Math.min(box.height, window.innerHeight - box.top - 8);
    if (box.width < 320 || height < 120 || box.top < 0) {
        throw new Error(`merge clip ${path} ${box.x},${box.y} ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height,
    });
}

describe('entity merge opacity', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('networkle');
        bootstrapTestBus({ factories: [entitiesResource, entityTypesResource, entityMergeOp] });
        seedNetworkle();
        await ensureTokensLoaded();
        await setViewport({ width: 1280, height: 980 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('обмен сторон гаснет общей непрозрачностью на время слияния', async () => {
        let merges = 0;
        platformWs.request = (opts) => {
            if (opts.type === 'networkle/entities/item_requested') {
                const payload = opts.payload;
                if (typeof payload !== 'object' || payload === null || !('entity_id' in payload) || typeof payload.entity_id !== 'string') {
                    throw new Error('merge get requires entity_id');
                }
                const row = payload.entity_id === 'ent-north'
                    ? entity('ent-north', 'Северная верфь')
                    : entity('ent-south', 'Южная верфь');
                return Promise.resolve(row);
            }
            if (opts.type === 'networkle/entity_types/list_requested') {
                return Promise.resolve({ items: [], total: 0 });
            }
            if (opts.type === 'networkle/entities/merge_requested') {
                merges += 1;
                return new Promise(() => {});
            }
            throw new Error(`unexpected merge command ${opts.type}`);
        };
        const stack = await fixture<TestEl>(html`
            <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
            <platform-modal-stack></platform-modal-stack>
        `);
        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('merge opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'networkle.entity_merge',
            props: { entityIdA: 'ent-north', entityIdB: 'ent-south', skipEnterMotion: true },
        });
        await elementUpdated(stack);
        const root = modal();
        seedNetworkle();
        await elementUpdated(root);
        await waitUntil(() => {
            const text = shadow(root).textContent;
            return text !== null && text.includes('Северная верфь') && text.includes('Южная верфь');
        }, 'merge sides', { timeout: 3000 });

        const content = shadow(root).querySelector('.modal-content');
        if (!(content instanceof HTMLElement)) throw new Error('merge content required');
        expect(getComputedStyle(content).paddingTop).to.equal('16px');
        expect(getComputedStyle(content).paddingLeft).to.equal('16px');
        const swap = swapButton(root);
        expect(swap.disabled).to.equal(false);
        expect(swap.getAttribute('title')).to.equal('Поменять местами');
        expect(getComputedStyle(swap).opacity).to.equal('1');
        expect(getComputedStyle(swap).width).to.equal('36px');
        expect(getComputedStyle(swap).height).to.equal('36px');
        expect(shadow(root).textContent).to.contain('Останется');
        expect(shadow(root).textContent).to.contain('Будет удалена');
        expect(shadow(root).textContent).to.contain('Конфликт');
        swap.click();
        await elementUpdated(root);
        expect(root._swapped).to.equal(true);
        swapButton(root).click();
        await elementUpdated(root);
        expect(root._swapped).to.equal(false);

        submitButton(root).click();
        await elementUpdated(root);
        expect(merges).to.equal(0);
        expect(shadow(root).textContent).to.contain('Сделайте выбор по всем конфликтным полям');
        const choice = [...shadow(root).querySelectorAll('button.opt')].find((node) => {
            return node instanceof HTMLButtonElement
                && node.textContent !== null
                && node.textContent.includes('Останется')
                && node.textContent.includes('Северная верфь');
        });
        if (!(choice instanceof HTMLButtonElement)) throw new Error('name choice required');
        choice.click();
        await elementUpdated(root);
        const panel = shadow(root).querySelector('.modal');
        if (!(panel instanceof HTMLElement)) throw new Error('merge panel required');
        await shoot(panel, READY_SHOT);
        for (const width of [320, 390]) {
            await setViewport({ width, height: 844 });
            await elementUpdated(root);
            expect(content.scrollWidth).to.be.at.most(content.clientWidth + 1);
            for (const side of shadow(root).querySelectorAll('.side')) {
                expect(side.scrollWidth).to.be.at.most(side.clientWidth + 1);
            }
            await executeServerCommand('review-screenshot', {
                path: `/tmp/networkle-merge-${width}.png`, x: 0, y: 0, width, height: 844,
            });
        }
        await setViewport({ width: 1280, height: 980 });
        await elementUpdated(root);

        submitButton(root).click();
        await waitUntil(() => swapButton(root).disabled === true, 'merge busy', { timeout: 3000 });
        await waitUntil(() => getComputedStyle(swapButton(root)).opacity === mutedOpacity, 'swap fade', { timeout: 3000 });
        expect(merges).to.equal(1);
        expect(getComputedStyle(swapButton(root)).cursor).to.equal('not-allowed');
        const swapped = root._swapped;
        swapButton(root).click();
        expect(root._swapped).to.equal(swapped);
        const submit = submitButton(root);
        expect(submit.disabled).to.equal(true);
        expect(submit.textContent).to.contain('Объединяем');
        const cancel = [...shadow(root).querySelectorAll('button.btn-secondary')].find((node) => node instanceof HTMLButtonElement);
        if (!(cancel instanceof HTMLButtonElement)) throw new Error('merge cancel required');
        expect(cancel.disabled).to.equal(true);
        submit.click();
        expect(merges).to.equal(1);
        await shoot(panel, BUSY_SHOT);

        const same = document.createElement('networkle-entity-merge-modal');
        if (!isMerge(same)) throw new Error('merge modal required');
        same.entityIdA = 'ent-yard';
        same.entityIdB = 'ent-yard';
        let thrown: unknown = null;
        try {
            same.connectedCallback();
        } catch (error) {
            thrown = error;
        }
        if (!(thrown instanceof Error) || !thrown.message.includes('entityIdA == entityIdB')) {
            throw new Error('same entity must throw');
        }
    });
});
