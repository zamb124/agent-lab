import type { PlatformElement } from '@platform/lib/platform-element/index.js';
import type { CrawlDomain, CrawlJob, CrawlPageFilterMetadata, CrawlUrlListItem } from '@platform/lib/events/wire/search.gen.js';

type Translator = Pick<PlatformElement, 't'>;
type Status = CrawlDomain['status'] | CrawlJob['status'] | CrawlUrlListItem['crawl_status'];

const STATUS_LABELS = {
    active: 'crawl_report_page.status_active',
    error: 'crawl_report_page.status_error',
    paused: 'crawl_report_page.status_paused',
    blocked: 'crawl_report_page.status_blocked',
    indexed: 'crawl_report_page.status_indexed',
    failed: 'crawl_report_page.status_failed',
    pending: 'crawl_report_page.status_pending',
    fetching: 'crawl_report_page.status_fetching',
    skipped: 'crawl_report_page.status_skipped',
    running: 'crawl_report_page.status_running',
    completed: 'crawl_report_page.status_completed',
} satisfies Record<Status, string>;

export function crawlStatusLabel(host: Translator, value: string): string {
    const labels: Readonly<Record<string, string>> = STATUS_LABELS;
    const key = labels[value];
    return typeof key === 'string' ? host.t(key) : value;
}

const TRIGGER_LABELS = {
    scheduler: 'crawl_report_page.trigger_scheduler',
    manual: 'crawl_report_page.trigger_manual',
    api: 'crawl_report_page.trigger_api',
} satisfies Record<CrawlJob['trigger'], string>;

export function crawlTriggerLabel(host: Translator, value: CrawlJob['trigger']): string {
    return host.t(TRIGGER_LABELS[value]);
}

const CATEGORY_LABELS = {
    gov: 'crawl_report_page.category_gov',
    wiki: 'crawl_report_page.category_wiki',
    ecommerce: 'crawl_report_page.category_ecommerce',
    social: 'crawl_report_page.category_social',
    docs: 'crawl_report_page.category_docs',
    media: 'crawl_report_page.category_media',
    news: 'crawl_report_page.category_news',
    forum: 'crawl_report_page.category_forum',
    blog: 'crawl_report_page.category_blog',
    tech: 'crawl_report_page.category_tech',
    finance: 'crawl_report_page.category_finance',
    sport: 'crawl_report_page.category_sport',
    education: 'crawl_report_page.category_education',
    health: 'crawl_report_page.category_health',
    travel: 'crawl_report_page.category_travel',
    auto: 'crawl_report_page.category_auto',
    real_estate: 'crawl_report_page.category_real_estate',
    law: 'crawl_report_page.category_law',
    culture: 'crawl_report_page.category_culture',
    science: 'crawl_report_page.category_science',
    reference: 'crawl_report_page.category_reference',
    jobs: 'crawl_report_page.category_jobs',
    food: 'crawl_report_page.category_food',
    lifestyle: 'crawl_report_page.category_lifestyle',
    gaming: 'crawl_report_page.category_gaming',
    tools: 'crawl_report_page.category_tools',
    unknown: 'crawl_report_page.category_unknown',
} satisfies Record<string, string>;

export function crawlCategoryLabel(host: Translator, value: string): string {
    const labels: Readonly<Record<string, string>> = CATEGORY_LABELS;
    const key = labels[value];
    return typeof key === 'string' ? host.t(key) : host.t('crawl_report_page.category_unknown');
}

const CONTENT_TYPE_LABELS = {
    article: 'crawl_report_page.content_type_article',
    news: 'crawl_report_page.content_type_news',
    blog: 'crawl_report_page.content_type_blog',
    product: 'crawl_report_page.content_type_product',
    documentation: 'crawl_report_page.content_type_documentation',
    tutorial: 'crawl_report_page.content_type_tutorial',
    guide: 'crawl_report_page.content_type_guide',
    faq: 'crawl_report_page.content_type_faq',
    review: 'crawl_report_page.content_type_review',
    interview: 'crawl_report_page.content_type_interview',
    opinion: 'crawl_report_page.content_type_opinion',
    press_release: 'crawl_report_page.content_type_press_release',
    research: 'crawl_report_page.content_type_research',
    case_study: 'crawl_report_page.content_type_case_study',
    changelog: 'crawl_report_page.content_type_changelog',
    support: 'crawl_report_page.content_type_support',
    catalog: 'crawl_report_page.content_type_catalog',
    landing: 'crawl_report_page.content_type_landing',
    reference: 'crawl_report_page.content_type_reference',
    wiki: 'crawl_report_page.content_type_wiki',
    tool: 'crawl_report_page.content_type_tool',
    forum: 'crawl_report_page.content_type_forum',
    legal: 'crawl_report_page.content_type_legal',
    event: 'crawl_report_page.content_type_event',
    recipe: 'crawl_report_page.content_type_recipe',
    obituary: 'crawl_report_page.content_type_obituary',
    report: 'crawl_report_page.content_type_report',
    transcript: 'crawl_report_page.content_type_transcript',
    directory: 'crawl_report_page.content_type_directory',
    portfolio: 'crawl_report_page.content_type_portfolio',
    other: 'crawl_report_page.content_type_other',
} satisfies Record<CrawlPageFilterMetadata['content_type'], string>;

export const CONTENT_TYPES = Object.keys(CONTENT_TYPE_LABELS);

export function crawlContentTypeLabel(host: Translator, value: string): string {
    const labels: Readonly<Record<string, string>> = CONTENT_TYPE_LABELS;
    const key = labels[value];
    return typeof key === 'string' ? host.t(key) : value;
}

export function crawlTransportLabel(host: Translator, value: CrawlUrlListItem['fetch_transport']): string {
    if (value === 'http') return host.t('crawl_report_page.transport_http');
    if (value === 'browser') return host.t('crawl_report_page.transport_browser');
    return '—';
}

export function textOrDash(value: string | null | undefined): string {
    return value ? value : '—';
}
