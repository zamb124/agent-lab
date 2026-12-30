/**
 * Таблицы отчёта Search, фильтры, обновление результатов и действия над доменами.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import frontendEn from '../../../../core/i18n/translations/en/frontend.json' with { type: 'json' };
import {
    crawlProfilesLoadOp,
    crawlSummaryLoadOp,
    crawlDomainsResource,
    crawlUrlsResource,
    crawlJobsResource,
    crawlQueueTickOp,
    crawlDomainRunOp,
    crawlDomainPatchOp,
    crawlDomainDeleteOp,
    crawlUrlRecrawlOp,
    crawlUrlDetailOp,
} from '@platform/lib/events/resources/search-crawl-report.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '../../../../apps/frontend/ui/pages/admin/crawl-report-page.js';
import '../../../../apps/frontend/ui/components/crawl-report/crawl-report-metadata-panels.js';
import { ensureTokensLoaded, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/crawl-label-tracking.png';
const realRequest = platformWs.request;

function seedFrontend() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, frontend: frontendEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'frontend' },
        { source: 'system' },
    );
}

async function report() {
    const page = await fixture<TestEl>(html`<frontend-crawl-report-page></frontend-crawl-report-page>`);
    seedFrontend();
    const root = shadow(page);
    await waitUntil(() => root.querySelector('tbody .identity') !== null);
    return root;
}

function clickButton(root: ParentNode, selector: string) {
    qs(shadow(qs(root, selector)), 'button').click();
}

describe('crawl report', function () {
    const requests: { type: string; payload: unknown }[] = [];
    this.timeout(30_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('frontend');
        requests.length = 0;
        platformWs.request = (opts) => {
            requests.push({ type: opts.type, payload: opts.payload });
            if (opts.type === 'search/crawl_profiles/list_requested') {
                return Promise.resolve({
                    items: [{
                        profile: { crawl_profile_id: 'runet_platform' },
                        search_index: { display_name: 'Runet', search_index_id: 'idx_runet' },
                    }],
                    total: 1,
                    limit: 200,
                    offset: 0,
                });
            }
            if (opts.type === 'search/crawl_profiles/summary_requested') {
                return Promise.resolve({
                    profile: {
                        profile: { crawl_profile_id: 'runet_platform' },
                        search_index: { display_name: 'Runet', search_index_id: 'idx_runet' },
                    },
                    domain_counts: [{ status: 'active', count: 1 }],
                    url_counts: [],
                    domains_total: 1,
                    domains_due: 0,
                    running_job: null,
                });
            }
            if (opts.type === 'search/crawl_domains/list_requested') {
                return Promise.resolve({
                    items: [{
                        crawl_domain_id: 'dom_1',
                        crawl_profile_id: 'runet_platform',
                        domain: 'example.com',
                        category: 'news',
                        status: 'active',
                        next_crawl_after: '2026-11-21T09:30:00.000Z',
                        created_at: '2026-11-01T09:30:00.000Z',
                        updated_at: '2026-11-20T09:30:00.000Z',
                        last_crawled_at: '2026-11-20T09:30:00.000Z',
                        last_error: null,
                    }],
                    total: 1,
                    limit: 200,
                    offset: 0,
                });
            }
            if (opts.type === 'search/crawl_urls/get_requested') {
                return Promise.resolve({
                    url: {
                        crawl_url_id: 'url_1', crawl_domain_id: 'dom_1', domain: 'example.com',
                        url: 'https://example.com/', crawl_status: 'indexed', document_id: 'doc_1',
                        structural_signals: { title: 'HTML title' },
                    },
                    extract_markdown: 'Original document',
                    indexed_content: {
                        document_id: 'doc_1', document_name: 'Search result', markdown: 'Indexed document',
                        filter_metadata: { content_type: 'article', primary_topic: 'Research', topic_tags: [], audience: 'general' },
                    },
                });
            }
            if (opts.type === 'search/crawl_urls/list_requested') {
                return Promise.resolve({
                    items: [{
                        crawl_url_id: 'url_1',
                        crawl_domain_id: 'dom_1',
                        domain: 'example.com',
                        url: 'https://example.com/' + 'a'.repeat(500),
                        fetch_transport: 'http',
                        crawl_status: 'failed',
                        last_error: 'HTTP 502 ' + 'b'.repeat(1000),
                    }],
                    total: 501, limit: 50, offset: 0,
                });
            }
            if (opts.type === 'search/crawl_jobs/list_requested') {
                return Promise.resolve({ items: [], total: 0, limit: 200, offset: 0 });
            }
            return Promise.resolve({});
        };
        bootstrapTestBus({
            factories: [
                crawlProfilesLoadOp,
                crawlSummaryLoadOp,
                crawlDomainsResource,
                crawlUrlsResource,
                crawlJobsResource,
                crawlQueueTickOp,
                crawlDomainRunOp,
                crawlDomainPatchOp,
                crawlDomainDeleteOp,
                crawlUrlRecrawlOp,
                crawlUrlDetailOp,
            ],
        });
        seedFrontend();
        await ensureTokensLoaded();
        await setViewport({ width: 1500, height: 1400 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('renders case-sensitive topic hints as shared read-only tags', async () => {
        const panel = await fixture<TestEl>(html`
            <crawl-report-structural-panel .signals=${{ topic_hints: ['EU', 'eu'] }}></crawl-report-structural-panel>
        `);
        seedFrontend();
        const tags = () => panel.shadowRoot?.querySelector('platform-field[mode="view"][type="array"]')
            ?.shadowRoot?.querySelector('platform-field-array')?.shadowRoot;
        await waitUntil(() => tags()?.querySelectorAll('.tag-label').length === 2);
        const root = tags();
        if (!root) throw new Error('topic tags required');
        expect(qsa(root, '.tag-label').map(tag => tag.textContent?.trim())).to.deep.equal(['EU', 'eu']);
        expect(root.querySelector('button, input')).to.equal(null);
    });

    it('колонки отчёта краула стоят на общем трекинге', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="probe" style="display:none;font-size:var(--text-xs);letter-spacing:var(--tracking-wide);"></span>
                <platform-island style="display:block;width:1320px;">
                    <frontend-crawl-report-page></frontend-crawl-report-page>
                </platform-island>
            </div>
        `);
        seedFrontend();
        await waitUntil(() => {
            const page = document.querySelector('frontend-crawl-report-page');
            if (!(page instanceof HTMLElement) || page.shadowRoot === null) return false;
            const header = page.shadowRoot.querySelector('page-header');
            const title = header?.shadowRoot?.textContent;
            const text = page.shadowRoot.textContent;
            return Boolean(title?.includes('Crawl report') && text?.includes('Domain') && text.includes('example.com'));
        }, 'crawl ready', { timeout: 4000 });

        const probe = document.querySelector('#probe');
        const page = document.querySelector('frontend-crawl-report-page');
        const heading = page instanceof HTMLElement ? page.shadowRoot?.querySelector('th') : null;
        if (!(probe instanceof HTMLElement) || !(heading instanceof HTMLElement) || !(page instanceof HTMLElement) || page.shadowRoot === null) {
            throw new Error('crawl heading required');
        }
        expect(getComputedStyle(heading).letterSpacing).to.equal(getComputedStyle(probe).letterSpacing);

        const table = page.shadowRoot.querySelector('table');
        if (!(table instanceof HTMLElement)) throw new Error('crawl table required');
        const stageBox = stage.getBoundingClientRect();
        const tableBox = table.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: stageBox.x,
            y: stageBox.y,
            width: stageBox.width,
            height: Math.ceil(tableBox.bottom - stageBox.top + 16),
        });
    });

    it('сохраняет домен и страницу после повторного обхода, сброс начинает с первой страницы', async () => {
        const root = await report();
        const reads = () => requests.filter(request => request.type === 'search/crawl_urls/list_requested');
        expect(reads()).to.have.length(0);
        qs(root, '.identity').click();
        await waitUntil(() => root.querySelector('td.transport') !== null);
        const first = { crawl_profile_id: 'runet_platform', domain: 'example.com', limit: 50, offset: 0 };
        expect(reads().at(-1)?.payload).to.deep.equal(first);
        clickButton(root, '.pager [icon="chevron-right"]');
        await waitUntil(() => reads().length === 2);
        clickButton(root, '.record-actions [icon="refresh"]');
        await waitUntil(() => reads().length === 3);
        expect(reads().slice(1).map(request => request.payload)).to.deep.equal([
            { ...first, offset: 50 }, { ...first, offset: 50 },
        ]);
        clickButton(root, 'platform-filter-bar [slot="actions"]');
        await waitUntil(() => reads().length === 4);
        expect(reads().at(-1)?.payload).to.deep.equal({ crawl_profile_id: 'runet_platform', limit: 50, offset: 0 });
    });

    it('не сжимает заголовки и статусы при длинном URL и раскрытии полной ошибки', async () => {
        const root = await report();
        qs(root, '.identity').click();
        await waitUntil(() => root.querySelector('details') !== null);
        const wrap = qs(root, '.records-table-scroll');
        const detail = qs<HTMLDetailsElement>(root, 'details');
        for (const width of [1440, 800, 390, 320]) {
            await setViewport({ width, height: 844 });
            for (const open of [false, true]) {
                detail.open = open;
                expect(wrap.scrollWidth, `overflow ${width}`).to.be.at.most(wrap.clientWidth + 1);
                const badge = qs(root, '.status');
                expect(badge.getBoundingClientRect().height).to.be.lessThan(36);
                if (width > 767) {
                    for (const header of qsa(root, 'th')) {
                        expect(header.scrollWidth, header.textContent).to.be.at.most(header.clientWidth + 1);
                        expect(header.offsetHeight).to.be.lessThan(60);
                    }
                } else {
                    expect(getComputedStyle(qs(root, 'thead')).display).to.equal('none');
                    expect(qs(root, 'td.transport').dataset.label).to.equal('Fetch via');
                }
                const reason = qs(root, '.reason');
                if (open) expect(reason.scrollWidth).to.be.at.most(reason.clientWidth + 1);
            }
        }
    });

    it('открывает одно меню домена и показывает графики только по запросу', async () => {
        const root = await report();
        expect(root.querySelector('crawl-report-charts-panel')).to.equal(null);
        clickButton(root, '.charts');
        await waitUntil(() => root.querySelector('crawl-report-charts-panel') !== null);
        const charts = shadow(qs(root, 'crawl-report-charts-panel'));
        await waitUntil(() => charts.querySelector('platform-mini-bar-chart') !== null);
        clickButton(root, '.record-actions [icon="more-vertical"]');
        await waitUntil(() => root.querySelector('platform-menu') !== null);
        const menu = shadow(qs(root, 'platform-menu'));
        await waitUntil(() => menu.querySelector('[data-menu-item="toggle"]') !== null);
        expect(qsa(menu, '[data-menu-item]').map(el => el.dataset.menuItem)).to.deep.equal(['add', 'edit', 'toggle', 'delete']);
        qs(menu, '[data-menu-item="toggle"]').click();
        await waitUntil(() => requests.filter(request => request.type === 'search/crawl_domains/list_requested').length === 2);
        const patch = requests.find(request => request.type === 'search/crawl_domains/update_requested');
        expect(patch?.payload).to.deep.equal({ crawl_domain_id: 'dom_1', crawl_profile_id: 'runet_platform', status: 'paused' });
        expect(root.querySelector('platform-menu')).to.equal(null);
    });

    it('в деталях показывает структуру, обогащение и обе версии страницы из Search', async () => {
        const modal = await fixture<TestEl>(html`
            <frontend-crawl-url-detail-modal .crawl_url_id=${'url_1'} .crawl_profile_id=${'runet_platform'}>
            </frontend-crawl-url-detail-modal>`);
        modal.open = true;
        const root = shadow(modal);
        await waitUntil(() => root.querySelector('.meta-grid') !== null);
        expect(root.textContent).to.include('example.com');
        const tabs = shadow(qs(root, 'platform-segmented-control'));
        await waitUntil(() => qsa(tabs, 'button').length === 5);
        for (const [index, label] of ['HTML title', 'Research', 'Original document', 'Indexed document'].entries()) {
            qs(tabs, `.segment-wrap:nth-child(${index + 2}) button`).click();
            await waitUntil(() => {
                const child = root.querySelector('crawl-report-structural-panel, crawl-report-filter-metadata-panel');
                return Boolean(root.textContent?.includes(label) || child?.shadowRoot?.textContent?.includes(label));
            }, label);
        }
        expect(requests.filter(request => request.type === 'search/crawl_urls/get_requested')).to.have.length(1);
    });
});
