/**
 * Дерево категорий меню: заголовок на общем трекинге,
 * пустой список, свёрнутая ветка и черновик имени.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';
import shopEn from '../../../../core/i18n/translations/en/shop.json' with { type: 'json' };
import '../../../../apps/shop/ui/components/shop-category-tree.js';

const SHOT_FILLED = '/tmp/shop-category-tree.png';
const SHOT_COLLAPSED = '/tmp/shop-category-tree-collapsed.png';
const SHOT_DRAFT = '/tmp/shop-category-tree-draft.png';
const SHOT_EMPTY = '/tmp/shop-category-tree-empty.png';

const LONG_NAME = 'Очень длинное название категории которое не помещается в рейку';

const CATEGORIES = [
    { shop_category_id: 'soups', parent_id: null, name: 'Супы', sort: 0, is_active: true },
    { shop_category_id: 'borscht', parent_id: 'soups', name: 'Борщ', sort: 0, is_active: true },
    { shop_category_id: 'long', parent_id: 'soups', name: LONG_NAME, sort: 1, is_active: true },
    { shop_category_id: 'orphan', parent_id: 'missing', name: 'Без родителя', sort: 1, is_active: true },
    { shop_category_id: 'seasonal', parent_id: null, name: 'Сезонное', sort: 2, is_active: false },
];

type Tree = HTMLElement & {
    categories: typeof CATEGORIES;
    expandedIds: string[];
    activeId: string | null;
    shadowRoot: ShadowRoot;
};

function seedShop() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, shop: shopEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'shop' },
        { source: 'system' },
    );
}

function tree(): Tree {
    const el = document.querySelector('shop-category-tree');
    if (!(el instanceof HTMLElement) || el.shadowRoot === null) {
        throw new Error('category tree required');
    }
    return el as Tree;
}

function rail(): HTMLElement {
    const el = document.querySelector('#rail');
    if (!(el instanceof HTMLElement)) throw new Error('category rail required');
    return el;
}

function labelRow(name: string): HTMLElement {
    const rows = tree().shadowRoot.querySelectorAll('.treeitem');
    for (const row of rows) {
        if (!(row instanceof HTMLElement)) continue;
        if (row.querySelector('.item-label')?.textContent?.trim() === name) return row;
    }
    throw new Error(`category row ${name} required`);
}

function editInput(): HTMLInputElement {
    const el = tree().shadowRoot.querySelector('.edit-input');
    if (!(el instanceof HTMLInputElement)) throw new Error('category edit input required');
    return el;
}

async function shoot(path: string) {
    const box = rail().getBoundingClientRect();
    if (box.width < 180 || box.height < 80 || box.bottom > window.innerHeight) {
        throw new Error(`category rail clip ${box.width}x${box.height} at ${box.top}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

describe('shop category tree label tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        setDefaultI18nNamespace('shop');
        seedShop();
        await ensureTokensLoaded();
        await setViewport({ width: 900, height: 860 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('заголовок на общем трекинге, дерево держит пустоту, свёртку и черновик', async () => {
        const creates: Array<{ parentId?: unknown; name?: unknown }> = [];
        const renames: Array<{ id?: unknown; name?: unknown }> = [];
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--island-page-inset);">
                <span id="probe" style="display:none;font-size:var(--text-xs);font-weight:var(--font-semibold);letter-spacing:var(--tracking-wide);"></span>
                <div id="rail" style="width:232px;box-sizing:border-box;border:1px solid var(--glass-border-subtle);border-radius:var(--radius-lg);background:var(--bg-surface);padding:var(--space-2);">
                    <shop-category-tree
                        .categories=${CATEGORIES}
                        .counts=${{ soups: 4, borscht: 2, seasonal: 1, orphan: 3 }}
                        .allCount=${12}
                        .activeId=${'soups'}
                        .expandedIds=${['soups']}
                        @tree-create=${(event: CustomEvent<{ parentId?: unknown; name?: unknown }>) => {
                            creates.push(event.detail);
                        }}
                        @tree-rename=${(event: CustomEvent<{ id?: unknown; name?: unknown }>) => {
                            renames.push(event.detail);
                        }}
                    ></shop-category-tree>
                </div>
            </div>
        `);
        const probe = document.querySelector('#probe');
        if (!(probe instanceof HTMLElement)) throw new Error('category probe required');
        seedShop();
        await elementUpdated(tree());
        await waitUntil(
            () => tree().shadowRoot.textContent?.includes('Categories') === true && tree().shadowRoot.textContent?.includes('Борщ') === true,
            'category tree rendered',
            { timeout: 4000 },
        );

        const title = tree().shadowRoot.querySelector('.head-title');
        if (!(title instanceof HTMLElement)) throw new Error('category title required');
        expect(title.textContent).to.equal('Categories');
        expect(getComputedStyle(title).letterSpacing).to.equal(getComputedStyle(probe).letterSpacing);
        expect(getComputedStyle(title).fontSize).to.equal(getComputedStyle(probe).fontSize);
        expect(getComputedStyle(title).fontWeight).to.equal(getComputedStyle(probe).fontWeight);

        const names = [...tree().shadowRoot.querySelectorAll('.item-label')].map((el) => el.textContent?.trim());
        expect(names).to.deep.equal(['All items', 'Супы', 'Борщ', LONG_NAME, 'Без родителя', 'Сезонное']);
        const child = labelRow('Борщ').closest('.row');
        if (!(child instanceof HTMLElement)) throw new Error('child row required');
        expect(child.style.paddingLeft).to.equal('14px');
        expect(labelRow('Супы').classList.contains('active')).to.equal(true);
        expect(labelRow('Супы').getAttribute('aria-expanded')).to.equal('true');
        expect(labelRow('Сезонное').classList.contains('off')).to.equal(true);
        expect(getComputedStyle(labelRow('Сезонное')).opacity).to.equal('0.5');
        expect(labelRow('Супы').querySelector('.count')?.textContent?.trim()).to.equal('4');
        expect(labelRow(LONG_NAME).querySelector('.count')?.textContent?.trim()).to.equal('0');
        expect(tree().shadowRoot.querySelector('.list .treeitem .count')?.textContent?.trim()).to.equal('12');
        const longLabel = labelRow(LONG_NAME).querySelector('.item-label');
        if (!(longLabel instanceof HTMLElement)) throw new Error('long category label required');
        expect(getComputedStyle(longLabel).textOverflow).to.equal('ellipsis');
        expect(longLabel.scrollWidth).to.be.greaterThan(longLabel.clientWidth);

        const movebar = tree().shadowRoot.querySelector('.movebar');
        if (!(movebar instanceof HTMLElement)) throw new Error('category movebar required');
        const moveButton = (name: string) => {
            const button = movebar.querySelector(`platform-button[title="${name}"]`);
            if (!(button instanceof HTMLElement)) throw new Error(`move button ${name} required`);
            return button;
        };
        expect(moveButton('Move up in menu').hasAttribute('disabled')).to.equal(true);
        expect(moveButton('Nest under previous sibling').hasAttribute('disabled')).to.equal(true);
        expect(moveButton('Move level up').hasAttribute('disabled')).to.equal(true);
        expect(moveButton('Move down in menu').hasAttribute('disabled')).to.equal(false);
        await shoot(SHOT_FILLED);

        tree().expandedIds = [];
        await elementUpdated(tree());
        expect(tree().shadowRoot.textContent).to.not.contain('Борщ');
        expect(labelRow('Супы').getAttribute('aria-expanded')).to.equal('false');
        await shoot(SHOT_COLLAPSED);
        tree().expandedIds = ['soups'];
        await elementUpdated(tree());

        const add = [...tree().shadowRoot.querySelectorAll('.add-row')].find((el) => el instanceof HTMLButtonElement);
        if (!(add instanceof HTMLButtonElement)) throw new Error('add category row required');
        add.click();
        await elementUpdated(tree());
        editInput().value = '   ';
        editInput().dispatchEvent(new Event('input', { bubbles: true }));
        editInput().dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        await elementUpdated(tree());
        expect(creates).to.deep.equal([]);
        expect(tree().shadowRoot.querySelector('.edit-input')).to.equal(null);

        add.click();
        await elementUpdated(tree());
        editInput().value = 'Гарниры';
        editInput().dispatchEvent(new Event('input', { bubbles: true }));
        await elementUpdated(tree());
        expect(editInput().value).to.equal('Гарниры');
        await shoot(SHOT_DRAFT);
        editInput().dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
        await elementUpdated(tree());
        expect(creates).to.deep.equal([]);
        expect(tree().shadowRoot.querySelector('.edit-input')).to.equal(null);

        const rename = labelRow('Супы').querySelector('platform-button[title="Rename"]');
        if (!(rename instanceof HTMLElement)) throw new Error('rename button required');
        rename.click();
        await elementUpdated(tree());
        expect(editInput().value).to.equal('Супы');
        editInput().dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        await elementUpdated(tree());
        expect(renames).to.deep.equal([]);

        rename.click();
        await elementUpdated(tree());
        editInput().value = '   ';
        editInput().dispatchEvent(new Event('input', { bubbles: true }));
        editInput().dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        await elementUpdated(tree());
        expect(renames).to.deep.equal([]);
        expect(labelRow('Супы').querySelector('.item-label')?.textContent?.trim()).to.equal('Супы');

        tree().categories = [];
        tree().activeId = null;
        await elementUpdated(tree());
        await waitUntil(
            () => tree().shadowRoot.textContent?.includes('Create the first category') === true,
            'empty category hint',
            { timeout: 4000 },
        );
        expect(tree().shadowRoot.querySelector('.movebar')).to.equal(null);
        expect([...tree().shadowRoot.querySelectorAll('.item-label')].map((el) => el.textContent?.trim())).to.deep.equal(['All items']);
        await shoot(SHOT_EMPTY);
        void stage;
    });
});
