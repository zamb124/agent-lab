/**
 * Меню каталога: выключенное удаление на общей непрозрачности,
 * владелец, участники, клик снаружи и закрытие после действия.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, sendKeys, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import documentsRu from '../../../../core/i18n/translations/ru/documents.json' with { type: 'json' };
import '@platform/lib/components/layout/platform-island.js';
import '../../../../apps/office/ui/components/office-explorer-tree.js';

const SHOT = '/tmp/office-catalog-menu-opacity.png';

type Menu = HTMLElement & {
    menuOpen: boolean;
    catalog: Record<string, unknown> | null;
    updateComplete: Promise<boolean>;
};

function seedDocuments(): void {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.ru;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'ru', bundle: { ...previous, documents: documentsRu } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'ru', default_namespace: 'documents' },
        { source: 'system' },
    );
}

function isMenu(el: Element): el is Menu {
    return el instanceof HTMLElement
        && el.shadowRoot !== null
        && 'menuOpen' in el
        && typeof el.menuOpen === 'boolean'
        && 'catalog' in el
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function menu(name: string): Menu {
    const el = document.querySelector(`office-entry-actions-menu[data-name="${name}"]`);
    if (el === null || !isMenu(el)) throw new Error(`catalog menu ${name} required`);
    return el;
}

function menuItems(root: Menu): ShadowRoot {
    const menu = shadow(root).querySelector('platform-menu');
    if (!menu?.shadowRoot) throw new Error('open platform-menu required');
    return menu.shadowRoot;
}

function item(root: Menu, label: string): HTMLButtonElement {
    const found = [...menuItems(root).querySelectorAll('button.item')].find((node) => {
        if (!(node instanceof HTMLButtonElement) || node.textContent === null) return false;
        return node.textContent.trim() === label;
    });
    if (!(found instanceof HTMLButtonElement)) throw new Error(`menu item ${label} required`);
    return found;
}

function itemLabels(root: Menu): string[] {
    return [...menuItems(root).querySelectorAll('button.item')].map((node) => {
        if (!(node instanceof HTMLButtonElement) || node.textContent === null) throw new Error('menu item text required');
        return node.textContent.trim();
    });
}

function readAction(event: Event): string {
    if (!(event instanceof CustomEvent)) throw new Error('menu event required');
    const detail: unknown = event.detail;
    if (typeof detail !== 'object' || detail === null || !('action' in detail)) throw new Error('menu action required');
    const action = detail.action;
    if (typeof action !== 'string' || action.length === 0) throw new Error('menu action required');
    return action;
}

describe('office catalog menu disabled opacity', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('documents');
        bootstrapTestBus();
        seedDocuments();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 860 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('uses one menu for right click and keyboard commands on the same tree node', async () => {
        const catalogs = [
            { catalog_id: 'team', title: 'Team', file_count: 0, is_owner: true },
            { catalog_id: 'shared', title: 'Shared', file_count: 0, is_owner: false },
        ];
        const tree = await fixture<TestEl>(html`<office-explorer-tree .catalogs=${catalogs}></office-explorer-tree>`);
        const root = shadow(tree);
        const target = root.querySelector('.treeitem');
        const owner = root.querySelector('office-entry-actions-menu');
        if (!target || !owner || !isMenu(owner)) throw new Error('catalog tree required');
        expect(root.querySelectorAll('office-entry-actions-menu').length).to.equal(1);
        const trigger = shadow(owner).querySelector('button');
        if (!trigger) throw new Error('catalog trigger required');
        const picks: string[] = [];
        tree.addEventListener('catalog-action', event => {
            const { catalog, action } = (event as CustomEvent).detail;
            picks.push(catalog.catalog_id + '/' + action);
        });
        target.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 310, clientY: 150 }));
        await elementUpdated(owner);
        await waitUntil(() => menuItems(owner).activeElement?.getAttribute('data-menu-item') === 'edit');
        await sendKeys({ press: 'Escape' });
        await elementUpdated(owner);
        expect(shadow(owner).activeElement === trigger).to.be.true;
        await sendKeys({ press: 'Enter' });
        await elementUpdated(owner);
        await waitUntil(() => menuItems(owner).activeElement?.getAttribute('data-menu-item') === 'edit');
        await sendKeys({ press: 'Enter' });
        expect(picks).to.deep.equal(['team/edit']);
        expect(owner.menuOpen).to.be.false;
    });

    it('restores focus on Escape and only offers deletion for missing content', async () => {
        await setViewport({ width: 320, height: 568 });
        await fixture<TestEl>(html`<office-entry-actions-menu data-name="missing"
            entry-label="Report.pdf" file-missing></office-entry-actions-menu>`);
        const entry = menu('missing');
        const trigger = shadow(entry).querySelector('button');
        if (!trigger) throw new Error('missing file trigger required');
        expect(trigger.getAttribute('aria-label')).to.include('Report.pdf');
        trigger.focus();
        await sendKeys({ press: 'ArrowDown' });
        await waitUntil(() => shadow(entry).querySelector('platform-menu')?.shadowRoot?.activeElement);
        expect(trigger.getAttribute('aria-expanded')).to.equal('true');
        expect([...menuItems(entry).querySelectorAll('button.item')].map(button => button.getAttribute('data-menu-item')))
            .to.deep.equal(['delete']);
        await sendKeys({ press: 'Escape' });
        await elementUpdated(entry);
        expect(trigger.getAttribute('aria-expanded')).to.equal('false');
        expect(shadow(entry).activeElement).to.equal(trigger);
        expect(shadow(entry).querySelector('platform-popover')).to.equal(null);
    });

    it('удаление без права берёт общую непрозрачность и не срабатывает', async () => {
        const actions: string[] = [];
        await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-6);padding:var(--space-6);align-items:flex-start;">
                <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
                <platform-island data-shot="locked" style="display:block;width:300px;height:420px;">
                    <div style="display:flex;justify-content:flex-end;">
                        <office-entry-actions-menu
                            data-name="locked"
                            menu-open
                            .catalog=${{ is_owner: true, company_visible: true, file_count: 1 }}
                            @action=${(event: Event) => { actions.push(readAction(event)); }}
                        ></office-entry-actions-menu>
                    </div>
                </platform-island>
                <platform-island data-shot="allowed" style="display:block;width:300px;height:460px;">
                    <div style="display:flex;justify-content:flex-end;">
                        <office-entry-actions-menu
                            data-name="allowed"
                            menu-open
                            .catalog=${{ is_owner: true, company_visible: false, file_count: 0 }}
                            @action=${(event: Event) => { actions.push(readAction(event)); }}
                        ></office-entry-actions-menu>
                    </div>
                </platform-island>
                <div style="position:absolute;left:-999px;top:0;">
                    <office-entry-actions-menu
                        data-name="guest" .catalog=${{ is_owner: false, file_count: 0 }}
                        @action=${(event: Event) => { actions.push(readAction(event)); }}
                    ></office-entry-actions-menu>
                    <office-entry-actions-menu data-name="closed" .catalog=${{ is_owner: true, file_count: 0 }}></office-entry-actions-menu>
                </div>
            </div>
        `);

        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('menu opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        const locked = menu('locked');
        await elementUpdated(locked);
        await waitUntil(() => {
            const open = menuItems(locked).querySelector('button.item');
            if (!(open instanceof HTMLButtonElement) || open.textContent === null) return false;
            const text = open.textContent.trim();
            return text === 'Открыть' || text === 'Open' || text === 'list.open';
        }, 'menu copy', { timeout: 5000 });
        seedDocuments();
        await waitUntil(() => {
            const open = menuItems(locked).querySelector('button.item');
            return open instanceof HTMLButtonElement && open.textContent !== null && open.textContent.trim() === 'Открыть';
        }, 'menu ru', { timeout: 3000 });
        await waitUntil(() => getComputedStyle(item(locked, 'Удалить')).opacity === mutedOpacity, 'delete faded', { timeout: 1000 });

        const lockedIsland = document.querySelector('platform-island[data-shot="locked"]');
        const allowedIsland = document.querySelector('platform-island[data-shot="allowed"]');
        if (!(lockedIsland instanceof HTMLElement) || lockedIsland.shadowRoot === null) throw new Error('locked island required');
        if (!(allowedIsland instanceof HTMLElement) || allowedIsland.shadowRoot === null) throw new Error('allowed island required');
        const lockedContent = lockedIsland.shadowRoot.querySelector('.island-content');
        const allowedContent = allowedIsland.shadowRoot.querySelector('.island-content');
        if (!(lockedContent instanceof HTMLElement) || !(allowedContent instanceof HTMLElement)) throw new Error('island content required');
        expect(getComputedStyle(lockedContent).paddingTop).to.equal('24px');
        expect(getComputedStyle(lockedContent).paddingLeft).to.equal('24px');
        expect(getComputedStyle(allowedContent).paddingTop).to.equal(getComputedStyle(lockedContent).paddingTop);
        expect(getComputedStyle(allowedContent).paddingLeft).to.equal(getComputedStyle(lockedContent).paddingLeft);

        const lockedMenu = shadow(locked).querySelector('platform-menu');
        if (!(lockedMenu instanceof HTMLElement)) throw new Error('locked menu panel required');
        const clipLeft = lockedIsland.getBoundingClientRect();
        const clipRight = allowedIsland.getBoundingClientRect();
        const allowedMenu = shadow(menu('allowed')).querySelector('platform-menu');
        if (!(allowedMenu instanceof HTMLElement)) throw new Error('allowed menu panel required');
        const menuBottom = Math.max(lockedMenu.getBoundingClientRect().bottom, allowedMenu.getBoundingClientRect().bottom);
        const shot = {
            x: clipLeft.x,
            y: clipLeft.y,
            width: clipRight.right - clipLeft.x,
            height: menuBottom - clipLeft.y + 16,
        };
        if (shot.width < 400 || shot.height < 180 || shot.y < 0 || shot.y + shot.height > window.innerHeight) {
            throw new Error(`menu clip ${shot.x},${shot.y} ${shot.width}x${shot.height}`);
        }
        await executeServerCommand('review-screenshot', { path: SHOT, ...shot });

        expect(itemLabels(locked)).to.deep.equal([
            'Открыть',
            'Редактировать',
            'Доступ',
            'RAG-индексация',
            'Подкаталог',
            'Удалить',
        ]);
        const lockedDelete = item(locked, 'Удалить');
        expect(lockedDelete.disabled).to.equal(true);
        expect(lockedDelete.classList.contains('is-danger')).to.equal(true);
        expect(getComputedStyle(lockedDelete).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(lockedDelete).cursor).to.equal('not-allowed');
        expect(getComputedStyle(item(locked, 'Открыть')).opacity).to.equal('1');
        const trigger = shadow(locked).querySelector('button.trigger');
        if (!(trigger instanceof HTMLButtonElement)) throw new Error('menu trigger required');
        expect(trigger.getAttribute('title')).to.equal('Действия');
        const triggerIcon = trigger.querySelector('platform-icon');
        if (!(triggerIcon instanceof HTMLElement)) throw new Error('menu icon required');
        expect(triggerIcon.getAttribute('name')).to.equal('more-vert');

        const allowed = menu('allowed');
        expect(itemLabels(allowed)).to.deep.equal([
            'Открыть',
            'Редактировать',
            'Доступ',
            'Участники',
            'RAG-индексация',
            'Подкаталог',
            'Удалить',
        ]);
        const allowedDelete = item(allowed, 'Удалить');
        expect(allowedDelete.disabled).to.equal(false);
        expect(getComputedStyle(allowedDelete).opacity).to.equal('1');
        expect(allowedDelete.classList.contains('is-danger')).to.equal(true);

        const guest = menu('guest');
        guest.menuOpen = true;
        await elementUpdated(guest);
        expect(itemLabels(guest)).to.deep.equal(['Открыть', 'Подкаталог']);
        expect(guest.catalog?.is_owner).to.equal(false);

        lockedDelete.click();
        expect(actions).to.deep.equal([]);
        expect(locked.menuOpen).to.equal(true);

        item(locked, 'Открыть').click();
        await elementUpdated(locked);
        expect(actions).to.deep.equal(['open']);
        expect(locked.menuOpen).to.equal(false);
        expect(shadow(locked).querySelector('platform-menu')).to.equal(null);

        trigger.click();
        await elementUpdated(locked);
        expect(locked.menuOpen).to.equal(true);
        // Only the top popover handles each outside pointer, even with several test fixtures open.
        await new Promise(requestAnimationFrame);
        for (const current of [locked, guest, allowed]) {
            document.body.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, composed: true }));
            await elementUpdated(current);
            expect(current.menuOpen).to.equal(false);
        }

        allowed.menuOpen = true;
        await elementUpdated(allowed);
        item(allowed, 'Участники').click();
        await elementUpdated(allowed);
        expect(actions).to.deep.equal(['open', 'members']);
        expect(allowed.menuOpen).to.equal(false);
        allowed.menuOpen = true;
        await elementUpdated(allowed);
        item(allowed, 'Удалить').click();
        await elementUpdated(allowed);
        expect(actions).to.deep.equal(['open', 'members', 'delete']);
        expect(allowed.menuOpen).to.equal(false);

        guest.menuOpen = true;
        await elementUpdated(guest);
        item(guest, 'Подкаталог').click();
        expect(actions[actions.length - 1]).to.equal('create-subcatalog');
        expect(guest.menuOpen).to.equal(false);

        const closed = menu('closed');
        expect(closed.menuOpen).to.equal(false);
        expect(shadow(closed).querySelector('platform-menu')).to.equal(null);
        const closedTrigger = shadow(closed).querySelector('button.trigger');
        if (!(closedTrigger instanceof HTMLButtonElement)) throw new Error('closed trigger required');
        closedTrigger.click();
        await elementUpdated(closed);
        expect(closed.menuOpen).to.equal(true);
        closedTrigger.click();
        await elementUpdated(closed);
        expect(closed.menuOpen).to.equal(false);
    });
});
