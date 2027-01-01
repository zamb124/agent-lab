/**
 * Проводник документов: заголовок корня того же кегля, что page-header,
 * а отступ тулбара равен краю острова.
 */

import { LitElement, html as litHtml } from 'lit';
import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport, sendKeys } from '@web/test-runner-commands';
import platformRu from '../../../../core/i18n/translations/ru/platform.json' with { type: 'json' };
import platformEn from '../../../../core/i18n/translations/en/platform.json' with { type: 'json' };
import documentsRu from '../../../../core/i18n/translations/ru/documents.json' with { type: 'json' };
import documentsEn from '../../../../core/i18n/translations/en/documents.json' with { type: 'json' };
import { documentsExplorerStyles } from '../../../../apps/office/ui/styles/documents-explorer.styles.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/office/ui/components/office-file-toolbar.js';
import '../../../../apps/office/ui/components/office-catalog-semantic-search-results.js';
import { ensureTokensLoaded, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/documents-title-inset.png';

class DocsInsetProbe extends LitElement {
    static override styles = [documentsExplorerStyles];

    override render() {
        return litHtml`<div class="main-toolbar"><slot></slot></div>`;
    }
}

if (customElements.get('docs-inset-probe') === undefined) {
    customElements.define('docs-inset-probe', DocsInsetProbe);
}

function seedDocuments(locale: 'en' | 'ru' = 'en') {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations[locale];
    const documents = locale === 'ru' ? documentsRu : documentsEn;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale, bundle: { ...previous, documents, platform: locale === 'ru' ? platformRu : platformEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale, default_namespace: 'documents' },
        { source: 'system' },
    );
}

function titleOf(selector: string): HTMLElement {
    const host = document.querySelector(selector);
    if (!(host instanceof HTMLElement) || host.shadowRoot === null) {
        throw new Error(`${selector} required`);
    }
    const header = host.matches('page-header') ? host : host.shadowRoot.querySelector('page-header');
    const title = header?.shadowRoot?.querySelector('.title');
    if (!(title instanceof HTMLElement)) throw new Error(`${selector} title required`);
    return title;
}

function metrics(node: HTMLElement) {
    const style = getComputedStyle(node);
    return { size: style.fontSize, weight: style.fontWeight, tracking: style.letterSpacing };
}

function islandInset(island: HTMLElement, title: HTMLElement): number {
    return title.getBoundingClientRect().left - island.getBoundingClientRect().left;
}

describe('documents explorer title', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('documents');
        bootstrapTestBus();
        seedDocuments();
        await ensureTokensLoaded();
        await setViewport({ width: 1800, height: 700 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('поиск по тексту работает без индекса и показывает адрес результата', async () => {
        seedDocuments('ru');
        const stage = await fixture<TestEl>(html`
            <div style="padding:12px">
                <office-file-toolbar page-title="Договоры" selection-search content-search-available search-mode="literal" search-query="порядок оплаты"></office-file-toolbar>
                <office-catalog-semantic-search-results
                    searched="2" query="порядок оплаты"
                    .items=${[{file_id:'doc', title:'Договор поставки № 47.docx', catalog_title:'Договоры', page:12, line:48, snippet:'4.2. Порядок оплаты согласован сторонами в приложении № 2.'}]}
                ></office-catalog-semantic-search-results>
            </div>
        `);
        const toolbar = qs(stage, 'office-file-toolbar');
        const root = shadow(toolbar);
        const results = shadow(qs(stage, 'office-catalog-semantic-search-results'));
        const modes = shadow(qs(root, '.search-mode-segment'));
        expect(qsa(modes, '.segment').length).to.equal(2);
        expect(qs(modes, '.segment[aria-pressed=true]').textContent.trim()).to.equal(documentsRu.toolbar.searchModeLiteral);
        expect(qs(results, '.result-card .result-meta').textContent).to.include('12');
        expect(qs(results, '.result-card .result-meta').textContent).to.include('48');
        expect(qs(results, 'mark').textContent).to.equal('Порядок оплаты');
        expect(qs(results, '[role="status"]').textContent).to.include('2');
        expect(Reflect.get(qs(root, '.search-field'), 'placeholder')).to.equal(documentsRu.toolbar.selectionPlaceholder);
        toolbar.setAttribute('semantic-search-available', '');
        await waitUntil(() => qsa(modes, '.segment').length === 3, 'semantic search available');
        const reviewWidths = async (mode: string) => {
            for (const width of [1200, 390, 320]) {
                await setViewport({width, height: 480});
                await new Promise(requestAnimationFrame);
                await executeServerCommand('review-screenshot', {path: '/tmp/documents-' + mode + '-' + width + '.png'});
                const field = qs(root, '.search-field').getBoundingClientRect();
                const buttons = qs(root, '.search-mode-segment').getBoundingClientRect();
                expect(buttons.height).to.equal(field.height);
                expect(buttons.right).to.be.at.most(width);
                expect(field.width).to.be.greaterThan(210);
                expect(qs(results, '.result-card').getBoundingClientRect().right).to.be.at.most(width);
            }
        };
        await reviewWidths('search');
        toolbar.setAttribute('search-mode', 'semantic');
        toolbar.setAttribute('search-query', 'Когда платить за поставку?');
        Reflect.set(qs(stage, 'office-catalog-semantic-search-results'), 'items', [{
            file_id: 'doc', title: 'Договор поставки № 47.docx', catalog_title: 'Договоры',
            page: 12, score: 0.7, snippet: '4.2. Покупатель оплачивает товар в течение 10 рабочих дней после приёмки.',
        }]);
        await waitUntil(() => Reflect.get(qs(root, '.search-field'), 'placeholder') === documentsRu.toolbar.semanticSelectionPlaceholder, 'selected files in semantic mode');
        expect(qs(results, '.result-card .result-meta').textContent.trim()).to.equal('Договоры · Стр. 12');
        expect(qs(results, '.result-score').textContent.trim()).to.equal('Оценка 0,700');
        await reviewWidths('semantic');
        qs(stage, 'office-catalog-semantic-search-results').setAttribute('failed', '');
        await waitUntil(() => !results.querySelector('.result-card'), 'failed search must clear previous hits');
        expect(qs(results, 'platform-empty-state').getAttribute('title')).to.equal(documentsRu.semantic_search.failed);
    });

    it('keeps the original controls and focus in the compact action list', async () => {
        seedDocuments('ru');
        await setViewport({ width: 320, height: 640 });
        const bar = await fixture<TestEl>(html`
            <office-file-toolbar style="display:block;margin:10px" page-title="Договоры отдела продаж"></office-file-toolbar>
        `);
        const root = shadow(bar);
        const header = shadow(qs(root, 'page-header'));
        const more = qs(header, '.more');
        const create = qs(root, 'platform-button[icon="plus"]');
        const action = qs(shadow(create), 'button');
        const label = qs(shadow(create), '.command-label');
        await waitUntil(() => create.slot === 'overflow');
        more.focus();
        more.click();
        await waitUntil(() => more.getAttribute('aria-expanded') === 'true' && label.offsetWidth > 0);
        const upload = qs(root, 'platform-button[icon="upload"]');
        const first = upload.slot === 'overflow' ? upload : create;
        await waitUntil(() => qs(shadow(first), 'button').matches(':focus'));
        expect(action.getAttribute('aria-label')).to.equal(documentsRu.list.newEmpty);
        expect(label.scrollWidth).to.be.at.most(label.clientWidth + 1);
        await executeServerCommand('review-screenshot', { path: '/tmp/documents-menu-320.png' });
        await sendKeys({ press: 'Escape' });
        await waitUntil(() => more.matches(':focus') && more.getAttribute('aria-expanded') === 'false');
        await setViewport({ width: 1200, height: 640 });
        await waitUntil(() => create.slot === 'actions');
        expect(qs(shadow(create), 'button')).to.equal(action);
    });

    it('оставляет заголовку каталога место рядом с поиском и режимами', async () => {
        seedDocuments('ru');
        await setViewport({ width: 1100, height: 640 });
        const bar = await fixture<TestEl>(html`
            <office-file-toolbar page-title="Все документы"></office-file-toolbar>
        `);
        const root = shadow(bar);
        const header = shadow(qs(root, 'page-header'));
        const title = qs(header, '.title');
        const tools = qs(root, '.tools');
        const create = qs(root, 'platform-button[icon="plus"]');
        await waitUntil(() => !qs(header, '.more').hidden && title.offsetWidth > 0);
        expect(create.slot).to.equal('actions');
        bar.setAttribute('page-title', 'Каталог a3daa81c4d67');
        bar.setAttribute('content-search-available', '');
        await waitUntil(() => !!root.querySelector('.search-mode-segment') && title.textContent?.includes('a3daa81c4d67') === true);
        expect(create.slot).to.equal('actions');
        expect(create.offsetWidth).to.equal(create.offsetHeight);
        const line = parseFloat(getComputedStyle(title).lineHeight);
        expect(title.offsetHeight).to.be.at.most(2 * line + 1);
        expect(title.getBoundingClientRect().right).to.be.at.most(tools.getBoundingClientRect().left);
        expect(bar.scrollWidth).to.be.at.most(bar.clientWidth);
    });

    it('переключатель вида и все действия помещаются в один ряд на телефоне', async () => {
        seedDocuments('ru');
        const probe = await fixture<TestEl>(html`
            <docs-inset-probe style="display:block">
                <office-file-toolbar page-title="Все документы"></office-file-toolbar>
            </docs-inset-probe>
        `);
        const toolbar = qs(probe, 'office-file-toolbar');
        const root = shadow(toolbar);
        const header = shadow(qs(root, 'page-header'));
        const trigger = qs(header, '.more');
        expect(qs(root, 'platform-button[icon=upload]').getAttribute('aria-label')).to.equal(documentsRu.list.upload);
        for (const width of [320, 375, 390, 430]) {
            await setViewport({ width, height: 700 });
            await waitUntil(() => !trigger.hidden && qs(root, 'platform-button[icon=plus]').slot === (width < 375 ? 'overflow' : 'actions'), 'actions fit');
            const views = shadow(qs(root, '.view-toggle'));
            const controls = [...qsa(views, '.segment'), ...qsa(root, 'platform-button[slot="actions"]'), trigger];
            const bounds = toolbar.getBoundingClientRect();
            const first = qs(views, '.segment').getBoundingClientRect();
            let right = bounds.left + bounds.width / 2;
            const title = qs(header, '.title').getBoundingClientRect();
            expect(title.y + title.height / 2).to.be.closeTo(first.y + first.height / 2, 1);
            for (const control of controls) {
                const box = control.getBoundingClientRect();
                expect(box.width).to.equal(32);
                expect(box.height).to.equal(32);
                expect(box.left).to.be.at.least(right);
                expect(box.right).to.be.at.most(bounds.right + 0.5);
                expect(box.y + box.height / 2).to.be.closeTo(first.y + first.height / 2, 0.5);
                expect(control.scrollWidth).to.be.at.most(control.clientWidth);
                expect(control.scrollHeight).to.be.at.most(control.clientHeight);
                right = box.right;
            }
        }
    });

    it('заголовок документов стоит на том же крае и тем же кеглем, что и остров', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island id="tasks-island" style="display:block;width:480px;height:280px;">
                    <page-header id="tasks" title="Задачи" subtitle="Остров"></page-header>
                </platform-island>
                <platform-island id="docs-island" padding="none" style="display:block;width:1100px;height:280px;">
                    <docs-inset-probe>
                        <office-file-toolbar id="docs" page-title="Документы"></office-file-toolbar>
                    </docs-inset-probe>
                </platform-island>
            </div>
        `);
        await waitUntil(
            () => titleOf('#tasks').textContent === 'Задачи' && titleOf('#docs').textContent === 'Документы',
            'titles ready',
            { timeout: 4000 },
        );
        seedDocuments();

        const tasksIsland = document.querySelector('#tasks-island');
        const docsIsland = document.querySelector('#docs-island');
        const probe = document.querySelector('docs-inset-probe');
        if (!(tasksIsland instanceof HTMLElement) || !(docsIsland instanceof HTMLElement) || !(probe instanceof HTMLElement) || probe.shadowRoot === null) {
            throw new Error('comparison islands required');
        }
        const islandPad = getComputedStyle(qs(shadow(tasksIsland as TestEl), '.island-content')).paddingLeft;
        const toolbarPad = getComputedStyle(qs(shadow(probe as TestEl), '.main-toolbar')).paddingLeft;
        expect(toolbarPad).to.equal(islandPad);
        expect(islandPad).to.not.equal('0px');

        const tasks = metrics(titleOf('#tasks'));
        const docs = metrics(titleOf('#docs'));
        expect(docs.size).to.equal(tasks.size);
        expect(docs.weight).to.equal(tasks.weight);
        expect(docs.tracking).to.equal(tasks.tracking);
        expect(Math.abs(islandInset(tasksIsland, titleOf('#tasks')) - islandInset(docsIsland, titleOf('#docs')))).to.be.below(0.5);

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
