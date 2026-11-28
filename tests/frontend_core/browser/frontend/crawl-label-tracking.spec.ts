/**
 * Заголовки таблицы отчёта краула используют общий широкий трекинг.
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
} from '@platform/lib/events/resources/search-crawl-report.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '../../../../apps/frontend/ui/pages/admin/crawl-report-page.js';
import { type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/crawl-label-tracking.png';
const realRequest = platformWs.request;

function loadTokens() {
    return new Promise<void>((resolve, reject) => {
        const existing = document.querySelector(`link[rel="stylesheet"][href="${TOKENS_HREF}"]`);
        if (existing) {
            resolve();
            return;
        }
        const link = document.createElement('link');
        link.rel = 'stylesheet';
        link.href = TOKENS_HREF;
        link.onload = () => resolve();
        link.onerror = () => reject(new Error(`tokens.css: ${TOKENS_HREF}`));
        document.head.appendChild(link);
    });
}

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

describe('crawl label tracking', function () {
    this.timeout(30_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('frontend');
        platformWs.request = (opts) => {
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
            if (opts.type === 'search/crawl_urls/list_requested' || opts.type === 'search/crawl_jobs/list_requested') {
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
            ],
        });
        seedFrontend();
        await loadTokens();
        await setViewport({ width: 1500, height: 1400 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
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
            const title = header instanceof HTMLElement ? header.shadowRoot?.textContent ?? '' : '';
            const text = page.shadowRoot.textContent ?? '';
            return title.includes('Crawl report') && text.includes('Domain') && text.includes('example.com');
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
});
