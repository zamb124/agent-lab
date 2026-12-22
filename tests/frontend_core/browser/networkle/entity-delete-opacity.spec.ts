/**
 * Удаление сущности: «Отмена» и «Удалить» на общей непрозрачности, пока запись грузится и пока удаляется.
 * Без id окно не открывается. После удаления уходим на заданный маршрут.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import networkleRu from '../../../../core/i18n/translations/ru/networkle.json' with { type: 'json' };
import { entitiesResource } from '../../../../apps/networkle/ui/events/resources/entities.resource.js';
import '@platform/lib/components/platform-modal-stack.js';
import '../../../../apps/networkle/ui/modals/entity-delete-modal.js';

const LOADING_SHOT = '/tmp/entity-delete-loading.png';
const READY_SHOT = '/tmp/entity-delete-ready.png';
const BUSY_SHOT = '/tmp/entity-delete-busy.png';
const realRequest = platformWs.request;

type DeleteModal = HTMLElement & {
    entityId: string;
    redirectRoute: string;
    connectedCallback: () => void;
    updateComplete: Promise<boolean>;
};

function isDelete(el: Element): el is DeleteModal {
    return el instanceof HTMLElement
        && 'entityId' in el
        && typeof el.entityId === 'string'
        && 'redirectRoute' in el
        && 'connectedCallback' in el
        && typeof el.connectedCallback === 'function'
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function modal(): DeleteModal {
    const el = document.querySelector('networkle-entity-delete-modal');
    if (el === null || !isDelete(el)) throw new Error('entity delete required');
    return el;
}

function panelOf(root: DeleteModal): HTMLElement {
    const panel = shadow(root).querySelector('.modal');
    if (!(panel instanceof HTMLElement)) throw new Error('delete panel required');
    return panel;
}

function buttonByText(root: DeleteModal, label: string): HTMLButtonElement {
    const found = [...shadow(root).querySelectorAll('button.btn')].find((node) => {
        return node instanceof HTMLButtonElement
            && node.textContent !== null
            && node.textContent.includes(label);
    });
    if (!(found instanceof HTMLButtonElement)) throw new Error(`delete button ${label} required`);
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

async function shoot(el: HTMLElement, path: string): Promise<void> {
    const box = el.getBoundingClientRect();
    if (box.width < 240 || box.height < 120 || box.top < 0 || box.bottom > window.innerHeight) {
        throw new Error(`delete clip ${path} ${box.x},${box.y} ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

describe('entity delete opacity', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('networkle');
        bootstrapTestBus({ factories: [entitiesResource] });
        seedNetworkle();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 860 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('удаление гасит отмену и подтверждение общей непрозрачностью', async () => {
        const loads: Array<(value: unknown) => void> = [];
        const removeWaits: Array<(value: unknown) => void> = [];
        let removes = 0;
        let navigated = '';
        platformWs.request = (opts) => {
            if (opts.type === 'networkle/entities/item_requested') {
                return new Promise((resolve) => {
                    loads.push(resolve);
                });
            }
            if (opts.type === 'networkle/entities/remove_requested') {
                removes += 1;
                return new Promise((resolve) => {
                    removeWaits.push(resolve);
                });
            }
            throw new Error(`unexpected delete command ${opts.type}`);
        };
        getPlatformBus().subscribeType(CoreEvents.ROUTER_NAVIGATE_REQUESTED, (event) => {
            const payload = event.payload;
            if (payload !== null && typeof payload === 'object' && 'routeKey' in payload && typeof payload.routeKey === 'string') {
                navigated = payload.routeKey;
            }
        });
        const stack = await fixture<TestEl>(html`
            <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
            <platform-modal-stack></platform-modal-stack>
        `);
        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('delete opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'networkle.entity_delete',
            props: { entityId: 'ent-yard', redirectRoute: 'notes', skipEnterMotion: true },
        });
        await elementUpdated(stack);
        const root = modal();
        seedNetworkle();
        await elementUpdated(root);
        await elementUpdated(root);
        seedNetworkle();
        await elementUpdated(root);
        await waitUntil(() => {
            const text = shadow(root).textContent;
            return text !== null && text.includes('Удалить эту сущность?') && shadow(root).querySelector('platform-spinner') !== null;
        }, 'delete loading', { timeout: 3000 });
        const cancel = buttonByText(root, 'Отмена');
        const confirm = buttonByText(root, 'Удалить');
        expect(cancel.disabled).to.equal(false);
        expect(confirm.disabled).to.equal(false);
        expect(getComputedStyle(cancel).opacity).to.equal('1');
        expect(getComputedStyle(confirm).opacity).to.equal('1');
        expect(shadow(root).textContent).to.contain('Сущность');
        const content = shadow(root).querySelector('.modal-content');
        if (!(content instanceof HTMLElement)) throw new Error('delete content required');
        expect(getComputedStyle(content).paddingTop).to.equal('16px');
        expect(getComputedStyle(content).paddingLeft).to.equal('16px');
        const warn = shadow(root).querySelector('.warn-icon');
        if (!(warn instanceof HTMLElement)) throw new Error('delete warning required');
        expect(getComputedStyle(warn).width).to.equal('56px');
        expect(getComputedStyle(warn).height).to.equal('56px');
        await shoot(panelOf(root), LOADING_SHOT);

        const load = loads[0];
        if (load === undefined) throw new Error('entity load required');
        const entity = {
            entity_id: 'ent-yard',
            name: 'Северная верфь',
            entity_type: 'organization',
        };
        for (const resolveLoad of loads) resolveLoad(entity);
        await waitUntil(() => {
            const text = shadow(root).textContent;
            return text !== null && text.includes('Северная верфь') && shadow(root).querySelector('platform-spinner') === null;
        }, 'entity loaded', { timeout: 3000 });
        expect(shadow(root).textContent).to.contain('Северная верфь');
        expect(shadow(root).textContent).to.contain('organization');
        expect(shadow(root).textContent).to.contain('Удалить эту сущность?');
        expect(shadow(root).querySelector('platform-spinner')).to.equal(null);
        expect(getComputedStyle(buttonByText(root, 'Отмена')).opacity).to.equal('1');
        expect(getComputedStyle(buttonByText(root, 'Удалить')).opacity).to.equal('1');
        await shoot(panelOf(root), READY_SHOT);

        buttonByText(root, 'Удалить').click();
        await waitUntil(() => {
            const button = shadow(root).querySelector('button.btn-danger');
            return button instanceof HTMLButtonElement
                && button.disabled === true
                && button.textContent !== null
                && button.textContent.includes('Удаление')
                && getComputedStyle(button).opacity === mutedOpacity;
        }, 'entity deleting', { timeout: 3000 });
        expect(removes).to.equal(1);
        expect(buttonByText(root, 'Отмена').disabled).to.equal(true);
        expect(getComputedStyle(buttonByText(root, 'Отмена')).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(buttonByText(root, 'Удаление')).cursor).to.equal('not-allowed');
        buttonByText(root, 'Удаление').click();
        buttonByText(root, 'Отмена').click();
        expect(removes).to.equal(1);
        expect(document.querySelector('networkle-entity-delete-modal')).to.equal(root);
        await shoot(panelOf(root), BUSY_SHOT);

        const remove = removeWaits[0];
        if (remove === undefined) throw new Error('entity remove required');
        remove({});
        await waitUntil(() => document.querySelector('networkle-entity-delete-modal') === null, 'delete closed', { timeout: 3000 });
        expect(navigated).to.equal('notes');

        const broken = document.createElement('networkle-entity-delete-modal');
        if (!isDelete(broken)) throw new Error('delete modal required');
        broken.entityId = 'ent-x';
        broken.redirectRoute = '';
        let thrown: unknown = null;
        try {
            broken.connectedCallback();
        } catch (error) {
            thrown = error;
        }
        if (!(thrown instanceof Error) || !thrown.message.includes('redirectRoute')) {
            throw new Error('empty redirect must throw');
        }
    });
});
