/** Мониторинг и управление обходами принадлежащего Search индекса. */
import { css, html, nothing, type CSSResultGroup, type PropertyDeclarations } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';
import { renderAccessDenied, renderLoadError } from '@platform/lib/components/platform-empty-state.js';
import type { PlatformMenu } from '@platform/lib/components/platform-menu.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type {
    CrawlDomain, CrawlUrlListItem, CrawlUrlsListPayload,
} from '@platform/lib/events/wire/search.gen.js';
import { formatPlatformNumber } from '@platform/lib/utils/format-platform-number.js';
import { responsiveTableStyles } from '@platform/lib/styles/shared/records.styles.js';
import { toolbarShellStyles } from '@platform/lib/styles/shared/toolbar-shell.styles.js';
import { iconCommandStyles } from '@platform/lib/styles/shared/button.styles.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-menu.js';
import '@platform/lib/components/platform-popover.js';
import '@platform/lib/components/platform-filter-bar.js';
import '@platform/lib/components/platform-segmented-control.js';
import '../../components/crawl-report/crawl-report-enrichment-tags.js';
import '../../components/crawl-report/crawl-report-running-banner.js';
import '../../components/crawl-report/crawl-report-charts-panel.js';
import { urlCount } from '../../components/crawl-report/crawl-report-metric-strip.js';
import {
    CONTENT_TYPES, crawlCategoryLabel, crawlContentTypeLabel, crawlStatusLabel, crawlTransportLabel, crawlTriggerLabel,
} from '../../components/crawl-report/crawl-report-labels.js';
import {
    crawlTableStyles, reportDate, reportLink, reportStatus, reportTable,
} from '../../components/crawl-report/crawl-report-table.js';
import { FrontendCrawlUrlDetailModal } from '../../modals/crawl-url-detail-modal.js';
import { FrontendCrawlDomainAddModal } from '../../modals/crawl-domain-add-modal.js';
import { FrontendCrawlDomainEditModal } from '../../modals/crawl-domain-edit-modal.js';
import { FrontendCrawlUrlAddModal } from '../../modals/crawl-url-add-modal.js';
import { FrontendCrawlProfileSettingsModal } from '../../modals/crawl-profile-settings-modal.js';

const ACTIVE_POLL_MS = 5000;
const PAGE_SIZE = 50;
const DOMAIN_STATUSES: CrawlDomain['status'][] = ['active', 'error', 'paused', 'blocked'];
const URL_STATUSES: CrawlUrlListItem['crawl_status'][] = ['indexed', 'failed', 'pending', 'fetching', 'skipped'];
type Tab = 'domains' | 'urls' | 'jobs';
type UrlFilters = Pick<CrawlUrlsListPayload, 'domain' | 'crawl_status' | 'content_type' | 'primary_topic' | 'enriched_only'>;
type FieldChange = CustomEvent<{ value: string }>;
type DomainMenu = { id: string; anchor: HTMLElement };

export class FrontendCrawlReportPage extends PlatformPage {
    static i18nNamespace = 'frontend';

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        responsiveTableStyles,
        toolbarShellStyles,
        crawlTableStyles,
        css`
            :host { display: block; min-width: 0; container: crawl-report / inline-size; }
            page-header { margin-bottom: var(--space-4); }
            .toolbar-shell {
                padding: 0;
                margin-bottom: var(--space-3);
                box-shadow: none;
                border: none;
                background: transparent;
            }
            .toolbar-shell > .toolbar-context { flex: 0 1 auto; flex-wrap: nowrap; }
            .domain-status { width: 12rem; }
            platform-filter-bar { margin-bottom: var(--space-3); }
            platform-filter-bar platform-field { flex: 1 1 8rem; }
            .pager {
                display: flex;
                gap: var(--space-1);
                align-items: center;
                font-size: var(--text-xs);
                font-variant-numeric: tabular-nums;
                color: var(--text-secondary);
                white-space: nowrap;
            }
            .pager span { margin-inline: var(--space-2); }
            .footer { display: flex; justify-content: flex-end; margin-top: var(--space-3); }
            @container crawl-report (max-width: 1150px) {
                .charts, .add-domain {
                    ${iconCommandStyles}
                    flex: none;
                    width: var(--control-min-tap-target);
                }
            }
            @container crawl-report (max-width: 767px) {
                .toolbar-shell > .toolbar-context { flex: 1 1 100%; justify-content: space-between; }
                .toolbar-shell > .toolbar-actions { flex: 1; }
                .domain-status { flex: 1; min-width: 0; }
                .pager span { margin-inline: 0; }
            }
            @container crawl-report (max-width: 455px) {
                .pager { margin-inline-start: auto; }
                .domain-status { flex-basis: 60%; }
                platform-segmented-control { flex: 1; }
            }
        `,
    ];

    static override properties: PropertyDeclarations = {
        tab: { state: true },
        showCharts: { state: true },
        menu: { state: true },
    };
    private declare tab: Tab;
    private declare showCharts: boolean;
    private declare menu: DomainMenu | null;

    private searchTimer: number | undefined;
    private readonly profiles = this.useOp('search/crawl_profiles_load');
    private readonly summaryOp = this.useOp('search/crawl_summary_load');
    private readonly lists = {
        domains: this.useResource('search/crawl_domains'),
        urls: this.useResource('search/crawl_urls'),
        jobs: this.useResource('search/crawl_jobs'),
    };
    private readonly queue = this.useOp('search/crawl_queue_tick');
    private readonly runDomain = this.useOp('search/crawl_domain_run');
    private readonly patchDomain = this.useOp('search/crawl_domain_patch');
    private readonly deleteDomain = this.useOp('search/crawl_domain_delete');
    private readonly recrawl = this.useOp('search/crawl_url_recrawl');

    private profileId = 'runet_platform';
    private domainStatus = '';
    private urlFilters: UrlFilters = {};
    private offsets = { domains: 0, urls: 0, jobs: 0 };
    private pollTimer: number | undefined;
    private loaded = false;

    constructor() {
        super();
        this.tab = 'domains';
        this.showCharts = false;
        this.menu = null;
    }

    private get profile() {
        return { crawl_profile_id: this.profileId };
    }

    private get summary() {
        const result = this.summaryOp.lastResult;
        return result?.profile.profile.crawl_profile_id === this.profileId ? result : null;
    }

    private get live() {
        const summary = this.summary;
        return summary && (summary.running_job || urlCount(summary, 'fetching') || urlCount(summary, 'pending'));
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.useDomEvent(document, 'visibilitychange', () => this.syncPollTimer());
    }

    override platformBusReady(): void {
        if (!this.loaded) {
            this.loaded = true;
            this.loadProfile();
        }
        this.syncPollTimer();
    }

    override disconnectedCallback(): void {
        window.clearTimeout(this.searchTimer);
        window.clearTimeout(this.pollTimer);
        this.pollTimer = undefined;
        super.disconnectedCallback();
    }

    protected override willUpdate(): void {
        if (this.loaded && this.isConnected) this.syncPollTimer();
    }

    protected override updated(): void {
        const tab = this.tab;
        const list = this.lists[tab];
        const total = list.listTotal;
        // Deleting the last item on the last page can leave an empty offset.
        if (total !== null && this.offsets[tab] > 0 && this.offsets[tab] >= total &&
            !list.loading && !list.refreshing && !list.error) {
            this.offsets[tab] = Math.max(0, Math.ceil(total / PAGE_SIZE) - 1) * PAGE_SIZE;
            this.loadList(tab);
        }
    }

    private syncPollTimer() {
        const list = this.lists[this.tab];
        if (!this.isConnected || document.hidden || !this.live || this.summaryOp.busy || list.loading || list.refreshing) {
            window.clearTimeout(this.pollTimer);
            this.pollTimer = undefined;
        } else if (this.pollTimer === undefined) {
            this.pollTimer = window.setTimeout(() => {
                this.pollTimer = undefined;
                if (this.isConnected && !document.hidden && this.live) this.refresh();
            }, ACTIVE_POLL_MS);
        }
    }

    private loadProfile() {
        if (!this.profiles.lastResult || this.profiles.error) this.profiles.run({ limit: 200, offset: 0 });
        this.summaryOp.run(this.profile);
        this.loadList('domains');
        this.loadList('jobs');
        if (this.tab === 'urls') this.loadList('urls');
    }

    private changeProfile(event: FieldChange) {
        const id = event.detail.value;
        if (!id || id === this.profileId) return;
        window.clearTimeout(this.searchTimer);
        this.profileId = id;
        this.menu = null;
        this.domainStatus = '';
        this.urlFilters = {};
        this.offsets = { domains: 0, urls: 0, jobs: 0 };
        this.loadProfile();
    }

    private refresh() {
        this.summaryOp.run(this.profile);
        this.loadList(this.tab);
    }

    private loadList(tab: Tab) {
        const query = { ...this.profile, limit: PAGE_SIZE, offset: this.offsets[tab] };
        if (tab === 'urls') this.lists.urls.load({ ...query, ...this.urlFilters });
        else if (tab === 'domains' && this.domainStatus) this.lists.domains.load({ ...query, status: this.domainStatus });
        else this.lists[tab].load(query);
    }

    private changeTab(event: CustomEvent<{ value: Tab }>) {
        const tab = event.detail.value;
        if (this.tab === tab) return;
        this.menu = null;
        window.clearTimeout(this.searchTimer);
        this.tab = tab;
        this.loadList(tab);
    }

    private filterUrls(filters: UrlFilters) {
        window.clearTimeout(this.searchTimer);
        this.tab = 'urls';
        this.menu = null;
        this.urlFilters = filters;
        this.offsets.urls = 0;
        this.loadList('urls');
    }

    private setFilter(field: keyof UrlFilters, event: FieldChange) {
        const filters = { ...this.urlFilters };
        const value = event.detail.value.trim();
        if (!value) delete filters[field];
        else if (field === 'enriched_only') filters.enriched_only = true;
        else filters[field] = value;
        if (field === 'domain' && value) {
            this.urlFilters = filters;
            window.clearTimeout(this.searchTimer);
            this.searchTimer = window.setTimeout(() => this.filterUrls(filters), 300);
        } else this.filterUrls(filters);
    }

    private renderHeader() {
        const selected = this.profiles.lastResult?.items.find(item => item.profile.crawl_profile_id === this.profileId);
        const index = selected?.search_index;
        const subtitle = [
            index ? this.t('crawl_report_page.index_name', { name: index.search_index_id }) : '',
            this.live ? this.t('crawl_report_page.auto_refresh_hint') : '',
        ].filter(Boolean).join(' · ');
        const values = this.profiles.lastResult?.items.map(({ profile, search_index }) => ({
            value: profile.crawl_profile_id,
            label: `${profile.crawl_profile_id} · ${search_index.display_name}`,
        }));
        const queueLabel = this.t('crawl_report_page.queue_tick');
        return html`
            <page-header title=${this.t('crawl_report_page.title')} .subtitle=${subtitle}>
                <platform-field toolbar slot="tools" mode="edit" type="enum" aria-label=${this.t('crawl_report_page.profile')}
                    .value=${this.profileId} .config=${{ values: values === undefined ? [] : values, allowBlank: false }}
                    @change=${this.changeProfile}></platform-field>
                <platform-button slot="actions" icon="play" aria-label=${queueLabel}
                    title=${this.t('crawl_report_page.queue_tick_hint')} ?loading=${this.queue.busy}
                    ?disabled=${!this.summary || this.queue.busy}
                    @click=${() => this.queue.run({ ...this.profile, trigger: 'manual' })}>${queueLabel}</platform-button>
                <platform-button slot="actions" variant="ghost" icon-only icon="refresh"
                    aria-label=${this.t('crawl_report_page.refresh')} ?disabled=${this.summaryOp.busy}
                    @click=${this.refresh}></platform-button>
                <platform-button slot="actions" variant="ghost" icon-only icon="settings"
                    aria-label=${this.t('crawl_report_page.profile_settings')} ?disabled=${!selected}
                    @click=${() => selected && this.openModal(FrontendCrawlProfileSettingsModal, {
                        ...this.profile, profile: selected.profile,
                    })}></platform-button>
            </page-header>
        `;
    }

    private renderTabs() {
        const summary = this.summary;
        const urlTotal = summary?.url_counts.reduce((sum, row) => sum + row.count, 0);
        const tab = (value: Tab, label: string, count?: number | null) => ({
            value, label, title: count == null ? label : `${label} · ${formatPlatformNumber(count, this.platformLocale)}`,
        });
        const items = [
            tab('domains', this.t('crawl_report_page.tab_domains'), summary?.domains_total),
            tab('urls', this.t('crawl_report_page.tab_urls'), urlTotal),
            tab('jobs', this.t('crawl_report_page.tab_jobs'), this.lists.jobs.listTotal),
        ];
        return html`
            <platform-segmented-control aria-label=${this.t('crawl_report_page.title')}
                .items=${items} .value=${this.tab} @change=${this.changeTab}></platform-segmented-control>
        `;
    }

    private renderPager() {
        const list = this.lists[this.tab];
        const total = list.listTotal;
        const offset = this.offsets[this.tab];
        if (total === null || (!total && !offset)) return nothing;
        const number = (value: number) => formatPlatformNumber(value, this.platformLocale);
        const range = this.t('crawl_report_page.range', {
            first: number(Math.min(total, offset + 1)), last: number(Math.min(total, offset + list.items.length)),
            total: number(total),
        });
        const move = (next: number) => {
            this.menu = null;
            this.offsets[this.tab] = Math.max(0, next);
            this.loadList(this.tab);
            this.renderRoot.querySelector('.toolbar-shell')?.scrollIntoView({ block: 'nearest' });
        };
        return html`
            <div class="pager">
                <span>${range}</span>
                ${total > PAGE_SIZE || offset ? html`
                    <platform-button icon-only icon="chevron-left" density="compact" variant="ghost"
                        aria-label=${this.t('crawl_report_page.previous_page')} ?disabled=${!offset || list.refreshing}
                        @click=${() => move(offset - PAGE_SIZE)}></platform-button>
                    <platform-button icon-only icon="chevron-right" density="compact" variant="ghost"
                        aria-label=${this.t('crawl_report_page.next_page')} ?disabled=${offset + PAGE_SIZE >= total || list.refreshing}
                        @click=${() => move(offset + PAGE_SIZE)}></platform-button>
                ` : nothing}
            </div>
        `;
    }

    private statusValues(statuses: string[]) {
        return [
            { value: '', label: this.t('crawl_report_page.all_statuses') },
            ...statuses.map(value => ({ value, label: crawlStatusLabel(this, value) })),
        ];
    }

    private renderDomainTools() {
        const add = this.t('crawl_report_page.add_domain');
        return html`
            <platform-field toolbar class="domain-status" mode="edit" type="enum"
                aria-label=${this.t('crawl_report_page.filter_domain_status')}
                .value=${this.domainStatus} .config=${{ values: this.statusValues(DOMAIN_STATUSES) }}
                @change=${(event: FieldChange) => {
                    this.menu = null;
                    this.domainStatus = event.detail.value;
                    this.offsets.domains = 0;
                    this.loadList('domains');
                }}></platform-field>
            <platform-button toolbar class="add-domain" icon="plus" variant="secondary" aria-label=${add}
                @click=${() => this.openModal(FrontendCrawlDomainAddModal, this.profile)}>${add}</platform-button>
        `;
    }

    private renderUrlFilters() {
        const filters = this.urlFilters;
        const topics = this.summary?.primary_topic_counts;
        const count = Object.keys(filters).length;
        const field = (key: keyof UrlFilters, label: string, values: { value: string; label: string }[]) => html`
            <platform-field mode="edit" type="enum" aria-label=${label}
                .value=${filters[key] === undefined ? '' : String(filters[key])} .config=${{ values }}
                @change=${(event: FieldChange) => this.setFilter(key, event)}></platform-field>
        `;
        return html`
            <platform-filter-bar .activeCount=${count}>
                <platform-field slot="search" type="string" input-type="search" mode="edit"
                    aria-label=${this.t('crawl_report_page.filter_url_domain')}
                    placeholder=${this.t('crawl_report_page.filter_url_domain')}
                    .value=${filters.domain} @change=${(event: FieldChange) => this.setFilter('domain', event)}></platform-field>
                ${field('crawl_status', this.t('crawl_report_page.filter_url_status'), this.statusValues(URL_STATUSES))}
                ${field('content_type', this.t('crawl_report_page.filter_content_type'), [
                    { value: '', label: this.t('crawl_report_page.all_types') },
                    ...CONTENT_TYPES.map(value => ({ value, label: crawlContentTypeLabel(this, value) })),
                ])}
                ${field('primary_topic', this.t('crawl_report_page.filter_primary_topic'), [
                    { value: '', label: this.t('crawl_report_page.all_topics') },
                    ...(topics === undefined ? [] : topics).map(({ status, count }) => ({
                        value: status, label: `${status} · ${formatPlatformNumber(count, this.platformLocale)}`,
                    })),
                ])}
                ${field('enriched_only', this.t('crawl_report_page.filter_enriched_only'), [
                    { value: '', label: this.t('crawl_report_page.any_enrichment') },
                    { value: 'true', label: this.t('crawl_report_page.filter_enriched_only_yes') },
                ])}
                ${count ? html`<platform-button slot="actions" variant="ghost" icon="close" icon-only
                    aria-label=${this.t('crawl_report_page.reset_filters')} @click=${() => this.filterUrls({})}
                ></platform-button>` : nothing}
            </platform-filter-bar>
        `;
    }

    private renderDomainMenu() {
        const menu = this.menu;
        if (!menu) return nothing;
        const row = this.lists.domains.byId[menu.id];
        if (!row) return nothing;
        const paused = row.status === 'paused';
        const ref = { ...this.profile, crawl_domain_id: row.crawl_domain_id };
        const items = [
            { id: 'add', icon: 'plus', label: this.t('crawl_report_page.add_url') },
            { id: 'edit', icon: 'edit', label: this.t('crawl_report_page.edit') },
            { id: 'toggle', icon: paused ? 'play' : 'pause', disabled: this.patchDomain.busy,
                label: paused ? this.t('crawl_report_page.resume_domain') : this.t('crawl_report_page.pause_domain') },
            { id: 'delete', icon: 'trash', label: this.t('crawl_report_page.delete'), danger: true, disabled: this.deleteDomain.busy },
        ];
        const select = async (event: CustomEvent<{ id: string }>) => {
            this.menu = null;
            menu.anchor.focus();
            switch (event.detail.id) {
                case 'add':
                    this.openModal(FrontendCrawlUrlAddModal, { ...ref, domain: row.domain });
                    break;
                case 'edit':
                    this.openModal(FrontendCrawlDomainEditModal, {
                        ...ref, domain: row.domain, status: row.status,
                        refresh_interval_seconds: row.refresh_interval_seconds,
                        include_url_patterns: row.include_url_patterns,
                        exclude_url_patterns: row.exclude_url_patterns,
                    });
                    break;
                case 'toggle':
                    this.patchDomain.run({ ...ref, status: paused ? 'active' : 'paused' });
                    break;
                case 'delete':
                    if (await platformConfirm(this.t('crawl_report_page.confirm_delete_domain', { domain: row.domain }), {
                        confirmText: this.t('crawl_report_page.delete'), confirmVariant: 'danger',
                    })) this.deleteDomain.run(ref);
                    break;
            }
        };
        return html`
            <platform-popover role="presentation" placement="bottom-end" .anchor=${menu.anchor} open
                @popover-open=${() => this.renderRoot.querySelector<PlatformMenu>('platform-menu')?.focusFirstItem()}
                @popover-dismiss=${() => { this.menu = null; }}>
                <platform-menu aria-label=${row.domain} .items=${items} @menu-select=${select}></platform-menu>
            </platform-popover>
        `;
    }

    private domainActions(row: CrawlDomain) {
        const id = row.crawl_domain_id;
        const request = this.runDomain.state.lastRequest?.payload;
        const open = this.menu?.id === id;
        return html`
            <div class="record-actions">
                <platform-button variant="ghost" density="compact" icon="play" icon-only
                    ?loading=${this.runDomain.busy && isPlainRecord(request) && request.crawl_domain_id === id}
                    ?disabled=${this.runDomain.busy} aria-label=${this.t('crawl_report_page.run_domain', { domain: row.domain })}
                    @click=${() => this.runDomain.run({ ...this.profile, crawl_domain_id: id })}></platform-button>
                <platform-button variant="ghost" density="compact" icon="more-vertical" icon-only
                    ?loading=${[this.patchDomain, this.deleteDomain].some(op => {
                        const payload = op.state.lastRequest?.payload;
                        return op.busy && isPlainRecord(payload) && payload.crawl_domain_id === id;
                    })}
                    aria-label=${`${this.t('crawl_report_page.col_actions')} · ${row.domain}`} aria-expanded=${String(open)}
                    @click=${(event: MouseEvent) => {
                        const anchor = event.currentTarget;
                        if (anchor instanceof HTMLElement) this.menu = open ? null : { id, anchor };
                    }}></platform-button>
            </div>
        `;
    }

    private domainsTable() {
        return reportTable(this.t('crawl_report_page.tab_domains'), this.lists.domains.items, row => row.crawl_domain_id, [
            { kind: 'primary', label: this.t('crawl_report_page.col_domain'), cell: row =>
                reportLink(row.domain, crawlCategoryLabel(this, row.category), this.t('crawl_report_page.view_urls'),
                    () => this.filterUrls({ domain: row.domain })) },
            { kind: 'state', label: this.t('crawl_report_page.col_status'), cell: row =>
                reportStatus(row.status, crawlStatusLabel(this, row.status), row.last_error) },
            { kind: 'date', label: this.t('crawl_report_page.col_last_crawled'), cell: row =>
                reportDate(row.last_crawled_at, this.platformLocale) },
            { kind: 'date', label: this.t('crawl_report_page.col_next_crawl'), cell: row =>
                reportDate(row.next_crawl_after, this.platformLocale) },
            { kind: 'record-controls', label: this.t('crawl_report_page.col_actions'), cell: row => this.domainActions(row) },
        ]);
    }

    private urlActions(row: CrawlUrlListItem) {
        const request = this.recrawl.state.lastRequest?.payload;
        return html`
            <div class="record-actions">
                <platform-button icon="globe" icon-only variant="ghost" density="compact"
                    aria-label=${`${this.t('crawl_report_page.view_urls')} · ${row.domain}`}
                    @click=${() => this.filterUrls({ ...this.urlFilters, domain: row.domain })}></platform-button>
                <platform-button icon="refresh" icon-only variant="ghost" density="compact"
                    aria-label=${this.t('crawl_report_page.recrawl_url')} ?disabled=${this.recrawl.busy}
                    ?loading=${this.recrawl.busy && isPlainRecord(request) && request.crawl_url_id === row.crawl_url_id}
                    @click=${() => this.recrawl.run({ ...this.profile, crawl_url_id: row.crawl_url_id })}></platform-button>
            </div>
        `;
    }

    private urlsTable() {
        return reportTable(this.t('crawl_report_page.tab_urls'), this.lists.urls.items, row => row.crawl_url_id, [
            { kind: 'primary', label: this.t('crawl_report_page.col_url'), cell: row => {
                const title = row.enrichment_snapshot?.page_title ?? row.extract_title ?? row.structural_signals?.title;
                return reportLink(title ? title : row.domain, row.url, this.t('crawl_report_page.view_url_detail'),
                    () => this.openModal(FrontendCrawlUrlDetailModal, { ...this.profile, crawl_url_id: row.crawl_url_id }));
            } },
            { kind: 'state', label: this.t('crawl_report_page.col_status'), cell: row =>
                reportStatus(row.crawl_status, crawlStatusLabel(this, row.crawl_status), row.last_error) },
            { kind: 'enrichment', label: this.t('crawl_report_page.col_enrichment'), cell: row => html`
                <crawl-report-enrichment-tags compact .enrichmentSnapshot=${row.enrichment_snapshot}
                    .structuralSignals=${row.structural_signals}></crawl-report-enrichment-tags>` },
            { kind: 'transport', label: this.t('crawl_report_page.col_transport'), cell: row =>
                crawlTransportLabel(this, row.fetch_transport) },
            { kind: 'date', label: this.t('crawl_report_page.col_last_crawled'), cell: row =>
                reportDate(row.last_crawled_at, this.platformLocale) },
            { kind: 'record-controls', label: this.t('crawl_report_page.col_actions'), cell: row => this.urlActions(row) },
        ]);
    }

    private jobsTable() {
        const number = (value: number | undefined) => formatPlatformNumber(value, this.platformLocale);
        return reportTable(this.t('crawl_report_page.tab_jobs'), this.lists.jobs.items, row => row.crawl_job_id, [
            { kind: 'started', label: this.t('crawl_report_page.col_started'), cell: row => html`
                ${reportDate(row.started_at, this.platformLocale)}
                <span class="trigger">${crawlTriggerLabel(this, row.trigger)}</span>` },
            { kind: 'state', label: this.t('crawl_report_page.col_status'), cell: row =>
                reportStatus(row.status, crawlStatusLabel(this, row.status)) },
            { kind: 'number', label: this.t('crawl_report_page.col_fetched'), cell: row => number(row.urls_fetched) },
            { kind: 'number', label: this.t('crawl_report_page.col_indexed'), cell: row => number(row.urls_indexed) },
            { kind: 'number', label: this.t('crawl_report_page.col_enriched'), cell: row => number(row.urls_enriched) },
            { kind: 'number', label: this.t('crawl_report_page.col_errors'), cell: row => row.errors
                ? html`<span class="errors">${number(row.errors)}</span>` : number(row.errors) },
        ]);
    }

    private renderResults() {
        const list = this.lists[this.tab];
        if (list.error) return renderLoadError(this.t('crawl_report_page.load_failed'),
            this.t('crawl_report_page.refresh'), () => this.loadList(this.tab));
        if (!list.items.length) {
            if (list.loading || list.refreshing) return html`<platform-empty-state loading></platform-empty-state>`;
            const title = this.tab === 'domains' ? this.t('crawl_report_page.empty_domains')
                : this.tab === 'urls' ? this.t('crawl_report_page.empty_urls') : this.t('crawl_report_page.empty_jobs');
            return html`<platform-empty-state icon="globe" .title=${title}></platform-empty-state>`;
        }
        if (this.tab === 'domains') return this.domainsTable();
        if (this.tab === 'urls') return this.urlsTable();
        return this.jobsTable();
    }

    override render() {
        const summary = this.summary;
        const error = this.summaryOp.error;
        const refresh = this.t('crawl_report_page.refresh');
        if (error || this.profiles.error) {
            if (this.summaryOp.failureStatus === 403 || error?.includes('403')) {
                return renderAccessDenied(this.t('crawl_report_page.title'), this.t('crawl_report_page.forbidden'),
                    refresh, () => this.loadProfile());
            }
            const unavailable = this.summaryOp.failureStatus === 503 || error?.includes('503');
            return renderLoadError(unavailable ? this.t('crawl_report_page.unavailable') : this.t('crawl_report_page.load_failed'),
                refresh, () => this.loadProfile());
        }
        if (!summary) return html`<platform-empty-state loading></platform-empty-state>`;
        const list = this.lists[this.tab];
        const stats = this.t('crawl_report_page.charts_title');
        return html`
            ${this.renderHeader()}
            <crawl-report-metric-strip .summary=${summary}></crawl-report-metric-strip>
            <crawl-report-running-banner .runningJob=${summary.running_job}></crawl-report-running-banner>
            <div class="toolbar-shell">
                <div class="toolbar-group toolbar-context">
                    ${this.renderTabs()}
                    <platform-button toolbar class="charts" variant="ghost" icon="chart"
                        aria-label=${stats} aria-expanded=${String(this.showCharts)}
                        @click=${() => { this.showCharts = !this.showCharts; }}>${stats}</platform-button>
                </div>
                <div class="toolbar-group toolbar-actions">
                    ${this.tab === 'domains' ? this.renderDomainTools() : nothing}
                    ${this.renderPager()}
                </div>
            </div>
            ${this.showCharts ? html`
                <crawl-report-charts-panel .summary=${summary} .jobs=${this.lists.jobs.items}
                    .domains=${this.lists.domains.items}></crawl-report-charts-panel>` : nothing}

            ${this.tab === 'urls' ? this.renderUrlFilters() : nothing}
            <section aria-busy=${String(list.loading || list.refreshing)}>
                ${this.renderResults()}
            </section>
            ${list.listTotal !== null && list.listTotal > PAGE_SIZE && list.items.length
                ? html`<div class="footer">${this.renderPager()}</div>` : nothing}
            ${this.renderDomainMenu()}
        `;
    }
}

customElements.define('frontend-crawl-report-page', FrontendCrawlReportPage);
