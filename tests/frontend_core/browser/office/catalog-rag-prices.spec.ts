import { expect, fixture, fixtureCleanup, html, elementUpdated, waitUntil } from '../helpers/render.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { prices, signIn } from '../helpers/company-prices.js';
import { ensureTokensLoaded, shadow, qs, settleAnimations } from '../helpers/dom.js';
import { executeServerCommand, sendKeys, setViewport } from '@web/test-runner-commands';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import '@platform/lib/components/platform-modal-stack.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { catalogsResource } from '../../../../apps/office/ui/events/resources/catalogs.resource.js';
import {
    catalogRagStatusOp, catalogRagEnableOp, catalogRagDisableOp, catalogRagSettingsOp, catalogRagRebuildOp,
} from '../../../../apps/office/ui/events/resources/catalog-rag.resource.js';
import '../../../../apps/office/ui/modals/catalog-rag-modal.js';
import '../../../../apps/office/ui/components/office-file-toolbar.js';
import type { OfficeFileToolbar } from '../../../../apps/office/ui/components/office-file-toolbar.js';

const realRequest = platformWs.request;

describe('Office catalog indexing and search prices', function () {
    this.timeout(15000);
    beforeEach(async () => {
        await bootstrapLocalizedTestBus('documents', {
            factories: [catalogsResource, catalogRagStatusOp, catalogRagEnableOp, catalogRagDisableOp, catalogRagSettingsOp, catalogRagRebuildOp],
        });
        await ensureTokensLoaded();
        await setViewport({width: 860, height: 900});
        signIn('Альфа');
    });

    afterEach(() => {
        document.querySelectorAll('office-catalog-rag-modal').forEach(el => el.remove());
        fixtureCleanup();
        platformWs.request = realRequest;
    });

    it('previews the catalog override before semantic search without issuing a search', async () => {
        const quote = prices('Альфа', '0');
        quote.rates.push(
            {key: 'embedding', state: 'paid', amount: '0.003', example_quantity: 1000, example_total: '3'},
            {key: 'rerank', state: 'paid', amount: '0.005', example_quantity: 1000, example_total: '5'},
        );
        const commands: string[] = [];
        platformWs.request = async request => { commands.push(request.type); return quote; };
        const bar = await fixture<OfficeFileToolbar>(html`
            <office-file-toolbar page-title="Договоры" content-search-available semantic-search-available
                .searchOptions=${{rerank: false}}></office-file-toolbar>`);
        const chip = qs(shadow(bar), 'platform-price-chip[action=retrieval]');
        const indexing = qs(shadow(bar), 'platform-price-chip[action=indexing]');
        const upload = qs(shadow(bar), '[icon=upload]');
        expect(upload.nextElementSibling).to.equal(indexing);
        const trigger = qs(shadow(chip), 'button');
        const info = qs(shadow(chip), 'article');
        await waitUntil(() => trigger.dataset.mode === 'free');
        expect(qs(info, '[data-alternative]').textContent).to.contain('0,003').and.not.contain('0,005');
        for (const width of [390, 1180]) {
            await setViewport({width, height: 640});
            await elementUpdated(bar);
            trigger.click();
            await waitUntil(() => trigger.getAttribute('aria-expanded') === 'true');
            const layer = qs(shadow(chip), 'platform-popover');
            await settleAnimations(layer);
            await settleAnimations(qs(shadow(layer), '[part="surface"]'));
            expect(trigger.getBoundingClientRect().width).to.be.greaterThan(15);
            expect(indexing.parentElement?.slot).to.equal('actions');
            expect(indexing.getBoundingClientRect().width).to.be.greaterThan(15);
            expect(upload.getBoundingClientRect().right).to.be.at.most(indexing.getBoundingClientRect().left);
            expect(indexing.getBoundingClientRect().right).to.be.at.most(width);
            expect(info.getBoundingClientRect().left).to.be.at.least(0);
            expect(info.getBoundingClientRect().right).to.be.at.most(width);
            await executeServerCommand('review-screenshot', {
                path: `/tmp/office-search-${width}.png`, x: 0, y: 0, width, height: 480,
            });
            await sendKeys({press: 'Escape'});
            await waitUntil(() => trigger.getAttribute('aria-expanded') === 'false');
        }
        bar.searchMode = 'semantic';
        await waitUntil(() => trigger.dataset.mode === 'paid');
        expect(info.querySelector('[data-alternative]')).to.equal(null);
        expect(info.textContent).to.contain('0,003').and.not.contain('0,005');
        bar.searchOptions = {channels: {semantic: false, lexical: true}, rerank: false};
        await waitUntil(() => trigger.dataset.mode === 'free');
        expect(info.textContent).not.to.contain('0,003');
        bar.semanticSearchAvailable = false;
        await elementUpdated(bar);
        expect(shadow(bar).querySelector('platform-price-chip')).to.equal(null);
        expect(commands).to.deep.equal(['frontend/billing/quotes_requested']);
    });

    for (const enabled of [false, true]) {
        it(`places one fee by ${enabled ? 'rebuild' : 'enable'} and preserves the search draft`, async () => {
            const quote = prices('Альфа', '0');
            quote.model_routes.llm_vision = 'free';
            quote.rates.push(
                {key: 'embedding', state: 'paid', amount: '0.003', example_quantity: 1000, example_total: '3'},
                {key: 'rerank', state: 'paid', amount: '0.005', example_quantity: 1000, example_total: '5'},
            );
            const commands: string[] = [];
            platformWs.request = async request => {
                commands.push(request.type);
                if (request.type === 'frontend/billing/quotes_requested') return quote;
                if (request.type === 'office/catalogs/rag_status_requested') return {
                    enabled, include_subcatalogs: false, totals: {}, rag_namespace_id: 'catalog-1',
                    platform_defaults: {channels: {lexical: true, semantic: true}, rerank: true},
                    search_options: {channels: {lexical: true, semantic: false}, rerank: false},
                };
                throw new Error('Unexpected change to catalog');
            };
            await fixture(html`<platform-modal-stack></platform-modal-stack>`);
            getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
                kind: 'office.catalog_rag', props: { catalogId: 'cat-1', catalogTitle: 'Договоры' },
            });
            await waitUntil(() => document.querySelector('office-catalog-rag-modal'));
            const modal = qs(document, 'office-catalog-rag-modal');
            const root = shadow(modal);
            const location = enabled ? '.footer-actions' : '.switch-label';
            await waitUntil(() => !!root.querySelector(`${location} platform-price-chip[action="indexing"]`));
            const chip = qs(root, 'platform-price-chip[action="indexing"]');
            await waitUntil(() => qs(shadow(chip), 'button').dataset.mode === 'paid');
            expect(root.querySelectorAll('platform-price-chip[action="indexing"]')).to.have.length(1);
            if (enabled) {
                const panel = qs(root, 'platform-rag-retrieval-panel');
                const search = qs(shadow(panel), 'platform-price-chip[action="retrieval"]');
                const button = qs(shadow(search), 'button');
                await waitUntil(() => button.dataset.mode === 'free');
                panel.dispatchEvent(new CustomEvent('change', {detail: {value: {usePlatformDefaults: false, retrievalMode: 'semantic', rerank: false}}}));
                await elementUpdated(modal);
                await waitUntil(() => button.dataset.mode === 'paid');
                expect(shadow(search).textContent).to.contain('0,003').and.not.contain('0,005');
            }
            expect(commands.sort()).to.deep.equal(['frontend/billing/quotes_requested', 'office/catalogs/rag_status_requested']);
            const price = qs(shadow(chip), 'button');
            await Promise.all(modal.getAnimations({subtree: true}).map(animation => animation.finished));
            expect(price.getBoundingClientRect().width).to.be.greaterThan(15);
            expect(price.getBoundingClientRect().bottom).to.be.at.most(900);
            await executeServerCommand('review-screenshot', {
                path: `/tmp/office-price-${enabled}.png`, x: 0, y: 0, width: 860, height: 900,
            });
        });
    }
});
