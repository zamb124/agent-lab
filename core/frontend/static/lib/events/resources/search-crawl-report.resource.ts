/**
 * Crawl report — admin monitoring of platform crawl pipeline.
 *
 * Владелец команд — сервис search (`search/crawl_*`, каталог SEARCH_OPERATIONS).
 * REST-зеркало: /search/api/v1/crawl/* (компания system, FGA company#admin).
 * Payload команд уходит as-is: контракт задаёт Pydantic-модель владельца.
 */

import { createAsyncOp, createResourceCollection } from '../index.js';
import type { EffectCtx } from '../contract.js';
import { isPlainRecord } from '../payload.js';
import type {
    CrawlDomain,
    CrawlDomainRunResponse,
    CrawlJob,
    CrawlJobQueuedResponse,
    CrawlProfileSummary,
    CrawlProfileWithIndex,
    CrawlUrl,
    CrawlUrlDetail,
    CrawlUrlListItem,
    OffsetPage_CrawlProfileWithIndex_,
    UpsertStats,
} from '../wire/search.gen.js';

const WS_TIMEOUT_MS = 8_000;

function profileId(payload: unknown): string | null {
    if (!isPlainRecord(payload)) return null;
    const id = payload.crawl_profile_id;
    return typeof id === 'string' && id.length > 0 ? id : null;
}

// Search list payloads contain only scalar filters, profile and pagination.
// Background refresh keeps rows mounted. A different page or scope starts clean.
function sameCrawlQuery(previous: unknown, next: unknown): boolean {
    if (!isPlainRecord(previous) || !isPlainRecord(next)) return false;
    const keys = Object.keys(previous);
    return keys.length === Object.keys(next).length && keys.every(key => previous[key] === next[key]);
}

const crawlList = {
    wsTimeoutMs: WS_TIMEOUT_MS,
    latestListOnly: true,
    listPreserveItemsOnRefresh: sameCrawlQuery,
    listQuery(payload: Record<string, unknown>) {
        if (!profileId(payload)) throw new Error('search/crawl: crawl_profile_id required');
        return payload;
    },
};

export const crawlProfilesLoadOp = createAsyncOp<OffsetPage_CrawlProfileWithIndex_>({
    name: 'search/crawl_profiles_load',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'search/crawl_profiles/list_requested',
    restMirror: { method: 'GET', path: '/search/api/v1/crawl/profiles' },
});

export const crawlSummaryLoadOp = createAsyncOp<CrawlProfileSummary>({
    name: 'search/crawl_summary_load',
    latestResultOnly: true,
    silent: true,
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'search/crawl_profiles/summary_requested',
    restMirror: { method: 'GET', path: '/search/api/v1/crawl/profiles/:crawl_profile_id/summary' },
});

export const crawlDomainsResource = createResourceCollection<CrawlDomain>({
    name: 'search/crawl_domains',
    baseUrl: '/search/api/v1/crawl/domains',
    idField: 'crawl_domain_id',
    operations: ['list'],
    transport: 'ws',
    ...crawlList,
    restMirror: { list: { method: 'GET', path: '/search/api/v1/crawl/domains' } },
});

export const crawlUrlsResource = createResourceCollection<CrawlUrlListItem>({
    name: 'search/crawl_urls',
    baseUrl: '/search/api/v1/crawl/urls',
    idField: 'crawl_url_id',
    operations: ['list'],
    transport: 'ws',
    ...crawlList,
    restMirror: { list: { method: 'GET', path: '/search/api/v1/crawl/urls' } },
});

export const crawlJobsResource = createResourceCollection<CrawlJob>({
    name: 'search/crawl_jobs',
    baseUrl: '/search/api/v1/crawl/jobs',
    idField: 'crawl_job_id',
    operations: ['list'],
    transport: 'ws',
    ...crawlList,
    restMirror: { list: { method: 'GET', path: '/search/api/v1/crawl/jobs' } },
});

type ReportList = typeof crawlDomainsResource | typeof crawlUrlsResource | typeof crawlJobsResource;

// Repeat the current read, never the mutation payload. A late write for a
// previous profile must not replace the report the operator is looking at.
function refreshReport(ctx: EffectCtx, payload: unknown, ...lists: ReportList[]): void {
    const id = profileId(payload);
    const state = ctx.getState();
    if (!id || !isPlainRecord(state)) return;
    const current = crawlSummaryLoadOp.selectors.lastRequest(state);
    if (current && profileId(current.payload) !== id) return;
    ctx.dispatch(crawlSummaryLoadOp.events.REQUESTED, { crawl_profile_id: id }, { source: 'local' });
    for (const list of lists) {
        const query = list.selectors.slice(state).lastListQuery?.payload;
        if (profileId(query) === id) ctx.dispatch(list.events.LIST_REQUESTED, query, { source: 'local' });
    }
}

export const crawlUrlDetailOp = createAsyncOp<CrawlUrlDetail>({
    name: 'search/crawl_url_detail',
    latestResultOnly: true,
    silent: true,
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'search/crawl_urls/get_requested',
    restMirror: { method: 'GET', path: '/search/api/v1/crawl/urls/:crawl_url_id' },
});

export const crawlQueueTickOp = createAsyncOp<CrawlJobQueuedResponse>({
    name: 'search/crawl_queue_tick',
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'search/crawl_jobs/queue_requested',
    restMirror: { method: 'POST', path: '/search/api/v1/crawl/jobs' },
    successToastKey: 'frontend:crawl_report_page.toast_queued',
    errorToastKey: 'common:action_failed',
    onSuccess(ctx, _result, event) {
        refreshReport(ctx, event.payload, crawlJobsResource);
    },
});

export const crawlDomainRunOp = createAsyncOp<CrawlDomainRunResponse>({
    name: 'search/crawl_domain_run',
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'search/crawl_domains/run_requested',
    restMirror: { method: 'POST', path: '/search/api/v1/crawl/domains/:crawl_domain_id/run' },
    successToastKey: 'frontend:crawl_report_page.toast_domain_queued',
    errorToastKey: 'common:action_failed',
    onSuccess(ctx, _result, event) {
        refreshReport(ctx, event.payload, crawlJobsResource, crawlDomainsResource);
    },
});

export const crawlProfilePatchOp = createAsyncOp<CrawlProfileWithIndex>({
    name: 'search/crawl_profile_patch',
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'search/crawl_profiles/update_requested',
    restMirror: { method: 'PATCH', path: '/search/api/v1/crawl/profiles/:crawl_profile_id' },
    successToastKey: 'frontend:crawl_report_page.toast_profile_saved',
    errorToastKey: 'common:action_failed',
    onSuccess(ctx, _result, event) {
        ctx.dispatch(crawlProfilesLoadOp.events.REQUESTED, { limit: 200, offset: 0 }, { source: 'local' });
        refreshReport(ctx, event.payload);
    },
});

export const crawlDomainCreateOp = createAsyncOp<CrawlDomain>({
    name: 'search/crawl_domain_create',
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'search/crawl_domains/create_requested',
    restMirror: { method: 'POST', path: '/search/api/v1/crawl/profiles/:crawl_profile_id/domains' },
    successToastKey: 'frontend:crawl_report_page.toast_domain_added',
    errorToastKey: 'common:action_failed',
    onSuccess(ctx, _result, event) {
        refreshReport(ctx, event.payload, crawlDomainsResource);
    },
});

export const crawlDomainPatchOp = createAsyncOp<CrawlDomain>({
    name: 'search/crawl_domain_patch',
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'search/crawl_domains/update_requested',
    restMirror: { method: 'PATCH', path: '/search/api/v1/crawl/domains/:crawl_domain_id' },
    successToastKey: 'frontend:crawl_report_page.toast_domain_saved',
    errorToastKey: 'common:action_failed',
    onSuccess(ctx, _result, event) {
        refreshReport(ctx, event.payload, crawlDomainsResource);
    },
});

export const crawlDomainDeleteOp = createAsyncOp<null>({
    name: 'search/crawl_domain_delete',
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'search/crawl_domains/remove_requested',
    restMirror: { method: 'DELETE', path: '/search/api/v1/crawl/domains/:crawl_domain_id' },
    successToastKey: 'frontend:crawl_report_page.toast_domain_deleted',
    errorToastKey: 'common:action_failed',
    onSuccess(ctx, _result, event) {
        refreshReport(ctx, event.payload, crawlDomainsResource);
    },
});

export const crawlUrlAddOp = createAsyncOp<UpsertStats>({
    name: 'search/crawl_url_add',
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'search/crawl_domains/urls_add_requested',
    restMirror: { method: 'POST', path: '/search/api/v1/crawl/domains/:crawl_domain_id/urls' },
    successToastKey: 'frontend:crawl_report_page.toast_urls_added',
    errorToastKey: 'common:action_failed',
    onSuccess(ctx, _result, event) {
        refreshReport(ctx, event.payload, crawlUrlsResource);
    },
});

export const crawlUrlRecrawlOp = createAsyncOp<CrawlUrl>({
    name: 'search/crawl_url_recrawl',
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'search/crawl_urls/recrawl_requested',
    restMirror: { method: 'POST', path: '/search/api/v1/crawl/urls/:crawl_url_id/recrawl' },
    successToastKey: 'frontend:crawl_report_page.toast_url_recrawl',
    errorToastKey: 'common:action_failed',
    onSuccess(ctx, _result, event) {
        refreshReport(ctx, event.payload, crawlUrlsResource);
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'search/crawl_profiles_load': typeof crawlProfilesLoadOp;
        'search/crawl_summary_load': typeof crawlSummaryLoadOp;
        'search/crawl_domains': typeof crawlDomainsResource;
        'search/crawl_urls': typeof crawlUrlsResource;
        'search/crawl_jobs': typeof crawlJobsResource;
        'search/crawl_url_detail': typeof crawlUrlDetailOp;
        'search/crawl_queue_tick': typeof crawlQueueTickOp;
        'search/crawl_domain_run': typeof crawlDomainRunOp;
        'search/crawl_profile_patch': typeof crawlProfilePatchOp;
        'search/crawl_domain_create': typeof crawlDomainCreateOp;
        'search/crawl_domain_patch': typeof crawlDomainPatchOp;
        'search/crawl_domain_delete': typeof crawlDomainDeleteOp;
        'search/crawl_url_add': typeof crawlUrlAddOp;
        'search/crawl_url_recrawl': typeof crawlUrlRecrawlOp;
    }
}
