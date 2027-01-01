/**
 * Wiki UI — регистрация компонентов и базовые контракты фабрик.
 */

import { expect, elementUpdated, fixture, fixtureCleanup, html, waitUntil } from '../helpers/render.js';
import { prices, signIn } from '../helpers/company-prices.js';
import { ensureTokensLoaded, shadow, qs, settlePopover } from '../helpers/dom.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { resetPlatformState, bootstrapTestBus, bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { collectFactories } from '@platform/lib/events/index.js';
import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';

import { WikiApp } from '../../../../apps/wiki/ui/app/wiki-app.js';
import { WIKI_PANEL_TABS } from '../../../../apps/wiki/ui/components/wiki-page-panel.js';
import '../../../../apps/wiki/ui/components/wiki-sidebar.js';
import '../../../../apps/wiki/ui/pages/wiki-home-page.js';
import '../../../../apps/wiki/ui/pages/wiki-page-view.js';
import '../../../../apps/wiki/ui/pages/wiki-search-page.js';
import '../../../../apps/wiki/ui/pages/wiki-history-page.js';
import '../../../../apps/wiki/ui/pages/wiki-public-preview-page.js';
import '../../../../apps/wiki/ui/components/sheets/wiki-outline-sheet.js';
import '../../../../apps/wiki/ui/components/sheets/wiki-tree-sheet.js';
import '../../../../apps/wiki/ui/modals/wiki-move-page-modal.js';
import '../../../../apps/wiki/ui/modals/wiki-page-access-modal.js';
import '../../../../apps/wiki/ui/modals/wiki-import-report-modal.js';
import { buildLineDiff } from '@platform/lib/utils/line-diff.js';
import type { TestEl } from '../helpers/dom.js';

describe('wiki ui', () => {
    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus();
    });

    it('регистрирует все элементы сервиса', () => {
        const tags = [
            'wiki-app',
            'wiki-sidebar',
            'wiki-home-page',
            'wiki-page-view',
            'wiki-search-page',
            'wiki-history-page',
            'wiki-public-preview-page',
            'wiki-move-page-modal',
            'wiki-page-access-modal',
            'wiki-import-report-modal',
            'wiki-outline-sheet',
            'wiki-tree-sheet',
            'wiki-page-panel',
        ];
        for (const tag of tags) {
            expect(customElements.get(tag), tag).to.exist;
        }
    });

    it('показывает условия поиска до ввода и учитывает настройки ранжирования', async () => {
        await bootstrapLocalizedTestBus('wiki', { factories: WikiApp.factories });
        await ensureTokensLoaded();
        await setViewport({width: 390, height: 640});
        const realRequest = platformWs.request;
        const quote = prices('Альфа', '0');
        quote.default_retrieval.rerank = false;
        quote.rates.push(
            {key: 'embedding', state: 'paid', amount: '0.002', example_quantity: 1000, example_total: '2'},
            {key: 'rerank', state: 'paid', amount: '0.008', example_quantity: 1000, example_total: '8'},
        );
        signIn('Альфа');
        let searches = 0;
        platformWs.request = async request => {
            if (request.type === 'frontend/billing/quotes_requested') return quote;
            searches++;
            return [];
        };
        try {
            const page = await fixture<HTMLElement>(html`<wiki-search-page></wiki-search-page>`);
            const chip = qs(shadow(page), 'platform-price-chip');
            const trigger = qs(shadow(chip), 'button');
            await waitUntil(() => trigger.dataset.mode === 'free');
            const modes = qs(shadow(page), 'platform-segmented-control');
            modes.dispatchEvent(new CustomEvent('change', {detail: {value: 'semantic'}}));
            await elementUpdated(page);
            await waitUntil(() => trigger.dataset.mode === 'paid');
            trigger.click();
            await waitUntil(() => trigger.getAttribute('aria-expanded') === 'true');
            await settlePopover(qs(shadow(chip), 'platform-popover'));
            const article = qs(shadow(chip), 'article');
            expect(article.textContent).to.contain('Альфа').and.contain('0,002').and.not.contain('0,008');
            const rect = article.getBoundingClientRect();
            expect(rect.right).to.be.at.most(390);
            expect(rect.left).to.be.at.least(0);
            expect(rect.top).to.be.at.least(modes.getBoundingClientRect().bottom);
            expect(trigger.getBoundingClientRect().width).to.be.greaterThan(15);
            await executeServerCommand('review-screenshot', {
                path: '/tmp/wiki-price-390.png', x: 0, y: 0, width: 390, height: 520,
            });
            modes.dispatchEvent(new CustomEvent('change', {detail: {value: 'lexical'}}));
            await waitUntil(() => trigger.dataset.mode === 'free');
            expect(article.querySelector('[data-primary]')).to.equal(null);
            expect(qs(article, '[data-alternative]').textContent).to.contain('0,002').and.not.contain('0,008');
            expect(searches).to.equal(0);
        } finally {
            fixtureCleanup();
            platformWs.request = realRequest;
        }
    });

    it('объявляет i18n namespace и ассистента сервиса', () => {
        expect(WikiApp.defaultI18nNamespace).to.equal('wiki');
        expect(WikiApp.platformAssistant.serviceId).to.equal('wiki');
        expect(WikiApp.platformAssistant.branchId).to.equal('wiki');
    });

    it('нижняя навигация ссылается на существующие маршруты и иконки', () => {
        const routeKeys = new Set(['wiki_home', 'wiki_page', 'wiki_page_history', 'wiki_search', 'wiki_public_preview']);
        for (const item of WikiApp.bottomNavItems) {
            if (typeof item.routeKey === 'string') {
                expect(routeKeys.has(item.routeKey), item.routeKey).to.be.true;
            }
            expect(typeof item.labelKey).to.equal('string');
            expect(typeof item.icon).to.equal('string');
            expect(item.icon).to.not.equal('list-tree');
            expect(item.icon).to.not.equal('more-horizontal');
        }
    });

    it('все фабрики сервиса собираются без конфликтов имён', () => {
        const collected = collectFactories(WikiApp.factories);
        expect(Object.keys(collected.slices).length).to.be.greaterThan(0);
    });

    it('каждая фабрика имеет уникальное имя', () => {
        const names = WikiApp.factories.map((factory) => factory.name);
        expect(new Set(names).size).to.equal(names.length);
    });

    it('операции markdown зарегистрированы приложением', () => {
        const names = WikiApp.factories.map((factory) => factory.name);
        expect(names).to.include.members([
            'wiki/page_markdown',
            'wiki/page_markdown_import',
            'wiki/page_markdown_create',
            'wiki/markdown_parse',
        ]);
    });

    it('browse Documents для picker — owner office/*', () => {
        const names = WikiApp.factories.map((factory) => factory.name);
        expect(names).to.include.members([
            'office/catalogs_list',
            'office/documents_list',
            'office/documents_search',
        ]);
    });

    it('операции доступа зарегистрированы приложением', () => {
        const names = WikiApp.factories.map((factory) => factory.name);
        expect(names).to.include.members([
            'wiki/access_read',
            'wiki/company_visible',
            'wiki/member_add',
            'wiki/member_remove',
            'wiki/public_link',
        ]);
    });

    it('модалка доступа создаётся при зарегистрированных фабриках', () => {
        resetPlatformState();
        bootstrapTestBus({ factories: WikiApp.factories });
        const modal = (document.createElement('wiki-page-access-modal') as TestEl);
        expect(customElements.get('wiki-page-access-modal')).to.exist;
        expect(modal.useOp).to.be.a('function');
        expect(modal._companyVisible).to.exist;
        expect(modal._access).to.exist;
    });
});

describe('wiki sidebar recent collapse', () => {
    const STORAGE_KEY = platformStorageKey('wiki', 'sidebar.recent');

    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus({ factories: WikiApp.factories });
        window.localStorage.removeItem(STORAGE_KEY);
    });

    afterEach(() => {
        window.localStorage.removeItem(STORAGE_KEY);
    });

    function createSidebar() {
        return (document.createElement('wiki-sidebar') as TestEl);
    }

    it('без сохранённого состояния Recent развёрнут', () => {
        const sidebar = createSidebar();
        expect(sidebar._recentCollapsed).to.equal(false);
    });

    it('сохранённое свёрнутое состояние восстанавливается', () => {
        window.localStorage.setItem(STORAGE_KEY, JSON.stringify({ collapsed: true }));
        const sidebar = createSidebar();
        expect(sidebar._recentCollapsed).to.equal(true);
    });

    it('битое состояние Recent — ошибка, а не тихий дефолт', () => {
        const sidebar = createSidebar();
        window.localStorage.setItem(STORAGE_KEY, JSON.stringify({ collapsed: 'yes' }));
        expect(() => sidebar._readRecentCollapsed()).to.throw(/recent/);
    });

    it('переключение пишет состояние в storage', () => {
        const sidebar = createSidebar();
        sidebar._toggleRecent();
        expect(JSON.parse(window.localStorage.getItem(STORAGE_KEY)!)).to.deep.equal({
            collapsed: true,
        });
        sidebar._toggleRecent();
        expect(JSON.parse(window.localStorage.getItem(STORAGE_KEY)!)).to.deep.equal({
            collapsed: false,
        });
    });
});

describe('wiki page panel state', () => {
    const STORAGE_KEY = platformStorageKey('wiki', 'page.panel');

    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus({ factories: WikiApp.factories });
        window.localStorage.removeItem(STORAGE_KEY);
    });

    afterEach(() => {
        window.localStorage.removeItem(STORAGE_KEY);
    });

    function createPageView() {
        return (document.createElement('wiki-page-view') as TestEl);
    }

    it('без сохранённого состояния панель закрыта на оглавлении', () => {
        const view = createPageView();

        expect(view._panelOpen).to.equal(false);
        expect(view._panelTab).to.equal('outline');
    });

    it('сохранённое состояние восстанавливается при монтировании', () => {
        window.localStorage.setItem(STORAGE_KEY, JSON.stringify({ open: true, tab: 'history' }));

        const view = createPageView();

        expect(view._panelOpen).to.equal(true);
        expect(view._panelTab).to.equal('history');
    });

    it('битое состояние панели — ошибка, а не тихий дефолт', () => {
        const view = createPageView();
        window.localStorage.setItem(STORAGE_KEY, JSON.stringify({ open: true, tab: 'unknown' }));

        expect(() => view._restorePanelState()).to.throw(/панели/);
    });

    it('переключение вкладок пишет состояние в storage', () => {
        const view = createPageView();

        view._panelTab = 'comments';
        view._panelOpen = true;
        view._persistPanelState();

        expect(JSON.parse(window.localStorage.getItem(STORAGE_KEY)!)).to.deep.equal({
            open: true,
            tab: 'comments',
        });
    });

    it('вкладки панели объявлены единым списком без дублей', () => {
        expect(WIKI_PANEL_TABS).to.deep.equal(['outline', 'backlinks', 'comments', 'history']);
        expect(new Set(WIKI_PANEL_TABS).size).to.equal(WIKI_PANEL_TABS.length);
    });

    it('wiki-page-view открывает обложку через file picker helper', () => {
        const view = createPageView();
        expect(typeof view._openCoverPicker).to.equal('function');
        expect(typeof view._openFilePicker).to.equal('function');
        expect(typeof view._wikiFileCreateSpec).to.equal('function');
        expect(view._openCoverPicker.toString()).to.include('_openFilePicker');
        expect(view._openCoverPicker.toString()).to.not.include('prompt');
    });
});

describe('buildLineDiff', () => {
    it('сохраняет неизменённые строки между далёкими правками в длинном файле', () => {
        const lines = Array.from({length: 4000}, (_, index) => String(index));
        const before = lines.join('\n');
        lines.splice(3800, 0, 'inserted');
        lines.splice(30, 1, 'replaced');
        const rows = buildLineDiff(before, lines.join('\n'));
        expect(rows.filter(row => row.kind !== 'same').map(row => row.text)).to.deep.equal(['30', 'replaced', 'inserted']);
    });

    it('восстанавливает обе версии при перестановке, повторах и добавлении перевода строки', () => {
        for (const [before, after] of [['a\nb\na', 'a\na\nb\n'], ['a\nb', 'b\na'], ['a\n'.repeat(1500), 'b\n'.repeat(1500)]] as const) {
            const rows = buildLineDiff(before, after);
            expect(rows.filter(row => row.kind !== 'added').map(row => row.text).join('\n')).to.equal(before);
            expect(rows.filter(row => row.kind !== 'removed').map(row => row.text).join('\n')).to.equal(after);
            expect(rows.some(row => row.kind === 'added')).to.equal(true);
        }
    });

    it('одинаковый текст не даёт изменений', () => {
        const rows = buildLineDiff('первая\nвторая', 'первая\nвторая');
        expect(rows.every((row) => row.kind === 'same')).to.be.true;
    });

    it('отмечает добавленные строки', () => {
        const rows = buildLineDiff('первая', 'первая\nвторая');
        const added = rows.filter((row) => row.kind === 'added');
        expect(added.map((row) => row.text)).to.deep.equal(['вторая']);
    });

    it('отмечает удалённые строки', () => {
        const rows = buildLineDiff('первая\nвторая', 'первая');
        const removed = rows.filter((row) => row.kind === 'removed');
        expect(removed.map((row) => row.text)).to.deep.equal(['вторая']);
    });

    it('замена строки видна как удаление и добавление', () => {
        const rows = buildLineDiff('было', 'стало');
        expect(rows.map((row) => row.kind)).to.deep.equal(['removed', 'added']);
    });
});
