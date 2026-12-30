import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import '../../../../apps/frontend/ui/pages/admin/billing-admin-page.js';
import type { FrontendBillingAdminPage } from '../../../../apps/frontend/ui/pages/admin/billing-admin-page.js';
import {
    billingAdminFacets, companiesOverviewLoadOp, companyPricesLoadOp, companyPricesUpdateOp,
    companyResolveOp, defaultSettlementRulesLoadOp, pricesGlobalLoadOp, pricesGlobalUpdateOp,
    settlementRulesLoadOp, settlementRulesUpdateOp, systemAccessLeaveOp, usageReportLoadOp,
} from '../../../../apps/frontend/ui/events/resources/billing-admin.resource.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { elementUpdated, expect, fixture, fixtureCleanup, html, waitUntil } from '../helpers/render.js';
import { setViewport } from '@web/test-runner-commands';
import { shot } from '../helpers/screenshot.js';
import { ensureTokensLoaded, qs, shadow } from '../helpers/dom.js';

const request = platformWs.request;

function catalog(company_id: string, rate: number) {
    const prices = { stt: { [company_id]: rate } };
    return {
        company_id, tariff_plan: 'basic', static_base: {}, storage_override: prices, effective: prices,
        tariff_multipliers: { stt: { [company_id]: 0.5 } }, unit_effective: { stt: { [company_id]: rate / 2 } },
    };
}

describe('Company scope of the system billing editor', function () {
    this.timeout(15000);
    beforeEach(async () => {
        await bootstrapLocalizedTestBus('frontend', { factories: [
            billingAdminFacets, companiesOverviewLoadOp, companyPricesLoadOp, companyPricesUpdateOp,
            companyResolveOp, defaultSettlementRulesLoadOp, pricesGlobalLoadOp, pricesGlobalUpdateOp,
            settlementRulesLoadOp, settlementRulesUpdateOp, systemAccessLeaveOp, usageReportLoadOp,
        ] });
        await ensureTokensLoaded();
    });

    afterEach(() => {
        fixtureCleanup();
        platformWs.request = request;
    });

    it('never substitutes global rates, reuses old rules or accepts out-of-order company replies', async () => {
        let release!: () => void;
        const blocked = new Promise<void>(resolve => { release = resolve; });
        const pending: string[] = [];
        platformWs.request = async ({type, payload}) => {
            if (type === 'frontend/platform_billing/prices_requested') return { ...catalog('global', 9), storage_override: null };
            const id = isPlainRecord(payload) ? payload.company_id : null;
            if (id === 'slow') {
                pending.push(type);
                await blocked;
            }
            if (id === 'failed') throw new WsTransportError('catalog unavailable', 'unavailable');
            if (type === 'frontend/platform_billing/settlement_rules_requested') {
                return { document: { version: 1, application_mode: 'first_win', rules: [], scope: id } };
            }
            if (type === 'frontend/platform_billing/company_prices_requested' && typeof id === 'string') {
                return catalog(id, id === 'latest' ? 0.00000000000002 : 0);
            }
            throw new Error(type);
        };
        const page = await fixture<FrontendBillingAdminPage>(html`
            <frontend-billing-admin-page ._tab=${'prices_rules'}></frontend-billing-admin-page>`);
        const choose = (value: string) => page._selectCompanyFromFacet({value, label: value});
        const cells = () => [...shadow(page).querySelectorAll('.stack > section:first-child table tbody tr:first-child td')]
            .map(td => td.textContent?.trim());
        await waitUntil(() => cells().includes('global'));
        await choose('first');
        await waitUntil(() => cells().includes('first'));
        expect(cells()[7]).to.equal('0');
        expect(page._rulesDraft).to.contain('first');
        const row = { category: 'stt', resource_name: 'first', price: '0' };
        expect(page._buildCatalog([row]).stt?.first).to.equal(0);
        for (const price of ['', ' ', '-1', 'Infinity', 'NaN']) {
            expect(() => page._buildCatalog([{ ...row, price }])).to.throw();
        }
        expect(() => page._buildCatalog([row, { ...row, price: '1' }])).to.throw();
        expect(() => page._buildCatalog([{ ...row, category: ' ' }])).to.throw();
        const slow = choose('slow');
        await waitUntil(() => pending.length === 2);
        await elementUpdated(page);
        expect(cells()).to.deep.equal([]);
        expect(page._rulesDraft).to.equal(null);
        expect(page._companyPricesDraft).to.equal(null);
        await choose('latest');
        await elementUpdated(page);
        expect(cells()).to.include('latest');
        expect(qs(shadow(page), '.badge-row').textContent).to.contain('Базовый');
        release();
        await slow;
        await elementUpdated(page);
        expect(cells().slice(4, 8)).to.deep.equal(['0,00000000000002', '0,00000000000002', '0,5', '0,00000000000001']);
        expect(page._companyPricesDraft?.map(row => row.resource_name)).to.deep.equal(['latest']);
        expect(page._rulesDraft).to.contain('latest');
        for (const width of [390, 1280]) {
            await setViewport({width, height: 900});
            const table = qs(shadow(page), '.stack > section:first-child');
            table.scrollIntoView();
            await elementUpdated(page);
            expect(table.scrollWidth).to.be.at.most(table.clientWidth + 1);
            await shot(table, `/tmp/company-admin-${width}.png`);
        }
        await choose('failed');
        await elementUpdated(page);
        expect(cells()).to.deep.equal([]);
        expect(page._companyPricesDraft).to.equal(null);
        expect(page._rulesDraft).to.equal(null);
    });
});
