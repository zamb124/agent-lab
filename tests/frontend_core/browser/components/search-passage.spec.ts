import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { collectFactories } from '@platform/lib/events/index.js';
import { registerFactory } from '@platform/lib/events/factory-registry.js';
import { namespacesResource } from '@platform/lib/events/resources/rag-namespaces.resource.js';
import { searchOp, searchDefaultsOp } from '@platform/lib/events/resources/rag-search.resource.js';
import { fixture, fixtureCleanup, html, expect, elementUpdated } from '../helpers/render.js';
import { ensureTokensLoaded, shadow, qs } from '../helpers/dom.js';
import { resetPlatformState, bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { SearchPage } from '../../../../apps/rag/ui/pages/search-page.js';

describe('Search passages', () => {
    afterEach(() => {
        fixtureCleanup();
        resetPlatformState();
    });

    it('opens only a referenced file, preserves page labels and clears stale passages', async () => {
        const factories = [namespacesResource, searchDefaultsOp, searchOp];
        const bus = await bootstrapLocalizedTestBus('rag', { slices: collectFactories(factories).slices });
        for (const factory of factories) registerFactory(factory);
        await ensureTokensLoaded();
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
        const page = await fixture<SearchPage>(html`
            <rag-search-page style="padding: 16px; box-sizing: border-box; min-height: 100vh" ._selectedNamespace=${'delivery'} ._query=${'Срок доставки'}></rag-search-page>
        `);
        expect(page).to.be.instanceOf(SearchPage);
        const root = shadow(page);
        bus.dispatch(searchOp.events.SUCCEEDED, {
            result: {
                namespace_id: 'delivery', query: 'Срок доставки', results: [
                    {
                        document_id: 'source', document_name: 'Договор поставки.pdf', page_index: 3,
                        heading_trail: ['Порядок доставки', 'Сроки'], ref: { file_id: 'file-47' },
                        content: 'Поставщик доставляет заказ в течение трёх рабочих дней после оплаты.', score: 6,
                    },
                    {
                        document_id: 'external', document_name: 'Приложение_к_договору_поставки_оборудования.pdf',
                        page_label: 'А.2', page_index: 5, content: 'Срок для удалённых складов указан в заявке.', score: 0.875,
                    },
                ],
            },
        });
        await elementUpdated(page);
        const cards = root.querySelectorAll('.result-card');
        expect(cards).to.have.length(2);
        expect(qs(root, '.result-meta').textContent).to.equal('Стр. 4 · Порядок доставки › Сроки');
        expect(qs(root, '.result-score').textContent).to.equal('Оценка 6,000');
        expect(cards[1]!.textContent).to.include('Стр. А.2');
        expect(cards[1]!.querySelector('button')).to.equal(null);
        const opened: string[] = [];
        page.addEventListener('platform-document-request', event => {
            if (!(event instanceof CustomEvent)) return;
            event.preventDefault();
            opened.push(event.detail.fileId);
        });
        const title = qs(root, 'button.result-title');
        expect(title.getAttribute('aria-label')).to.include('Договор поставки.pdf');
        title.click();
        expect(opened).to.deep.equal(['file-47']);
        for (const theme of ['light', 'dark']) {
            document.documentElement.setAttribute('data-theme', theme);
            for (const width of [960, 390, 320]) {
                await setViewport({ width, height: 860 });
                await new Promise(requestAnimationFrame);
                for (const card of cards) {
                    expect(card.getBoundingClientRect().right).to.be.at.most(width);
                    expect(card.scrollWidth).to.be.at.most(card.clientWidth + 1);
                }
                await executeServerCommand('review-screenshot', { path: '/tmp/search-passages-' + width + '-' + theme + '.png' });
            }
        }
        page._selectedNamespace = 'returns';
        await elementUpdated(page);
        expect(root.querySelector('.result-card')).to.equal(null);
        page._selectedNamespace = 'delivery';
        page._query = 'Тарифы';
        await elementUpdated(page);
        expect(root.querySelector('.result-card')).to.equal(null);
    });
});
