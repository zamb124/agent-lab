/**
 * GeoSourcesPage — хаб импорта: статус конвейера, источники с запуском,
 * курсоры возобновления, очередь обогащения, статистика и регионы (CRUD).
 *
 * Таблицы напрямую из op-результатов; «Импорт» ставит тик источника
 * в очередь geo — тяжёлая работа только в воркере.
 */

import { formatPlatformDate } from '@platform/lib/utils/format-platform-date.js';
import { geoDirectoryStyles } from '../styles/geo-shared.styles.js';
import { html, css } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import type { OpControllerOf, ResourceControllerOf } from '@platform/lib/base/use-resource.js';
import type {
    geoCursorResetOp,
    geoCursorsOp,
    geoEnrichOp,
    geoEnrichRetryOp,
    geoImportRunOp,
    geoImportStatusOp,
    geoRegionsResource,
    geoSourcesOp,
    geoStatsOp,
} from '@platform/lib/events/resources/geo-coverage.resource.js';
import type {
    GeoCursorItem,
    GeoRegionItem,
    GeoSourceItem,
    GeoStatsRow,
} from '@platform/lib/events/wire/geo.gen.js';
import '../modals/geo-region-editor-modal.js';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';

export class GeoSourcesPage extends PlatformPage {
    static i18nNamespace = 'geo';

    private _regionsCtl: ResourceControllerOf<typeof geoRegionsResource>;
    private _sourcesCtl: OpControllerOf<typeof geoSourcesOp>;
    private _statsCtl: OpControllerOf<typeof geoStatsOp>;
    private _statusCtl: OpControllerOf<typeof geoImportStatusOp>;
    private _runCtl: OpControllerOf<typeof geoImportRunOp>;
    private _cursorsCtl: OpControllerOf<typeof geoCursorsOp>;
    private _enrichCtl: OpControllerOf<typeof geoEnrichOp>;
    private _cursorResetCtl: OpControllerOf<typeof geoCursorResetOp>;
    private _enrichRetryCtl: OpControllerOf<typeof geoEnrichRetryOp>;

    static override styles = [
        PlatformPage.styles,
        geoDirectoryStyles,
        css`
            .grid { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--space-4); padding-bottom: var(--space-4); }
            .import-status { border-collapse: collapse; width: 100%; }
            .import-status td:first-child { width: 40%; }
            .import-status td { padding: var(--space-2); border-top: 1px solid var(--glass-border-subtle); }
            .card-head {
                flex-wrap: wrap;
                gap: var(--space-2);
                display: flex;
                align-items: center;
                justify-content: space-between;
                margin-bottom: var(--space-3);
            }
            .card-title { font-size: var(--text-lg); font-weight: var(--font-semibold); color: var(--text-primary); }
            .card-actions { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
            .num { font-variant-numeric: tabular-nums; }
            .err { color: var(--error); font-size: var(--text-xs); }
            .pill.off { background: var(--glass-solid-medium); color: var(--text-tertiary); }
            .pill.warn { background: var(--warning-bg); color: var(--warning); }
            .pill.err { background: var(--error-bg); color: var(--error); }
            .row-actions { display: flex; gap: var(--space-1); }
            .icon-btn {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                width: 28px;
                height: 28px;
                border: none;
                border-radius: var(--radius-full);
                background: transparent;
                color: var(--text-tertiary);
                cursor: pointer;
                transition: background 0.15s ease, color 0.15s ease;
            }
            .icon-btn:hover { background: var(--glass-solid-medium); color: var(--text-primary); }
            .icon-btn.danger:hover { color: var(--error); }
            .empty { padding: var(--space-4); text-align: center; color: var(--text-tertiary); font-size: var(--text-sm); }
            @media (max-width: 767px) {
                .card-actions platform-button { flex: 1 1 auto; }
                .icon-btn { width: var(--platform-bottom-nav-tap-target); height: var(--platform-bottom-nav-tap-target); }
                .stats-row { flex-wrap: wrap; }
                .stats-items, .import-status td { overflow-wrap: anywhere; }
                .import-status, .import-status tbody, .import-status tr { display: block; }
                .import-status td, .import-status td:first-child {
                    display: block;
                    width: auto;
                    padding: var(--space-2) 0;
                }
                .import-status td + td { border-top: 0; padding-top: 0; }
            }
            .stats-grid { display: grid; gap: var(--space-2); }
            .stats-row { display: flex; align-items: baseline; gap: var(--space-3); padding: var(--space-1) 0; border-top: 1px solid var(--glass-border-subtle); }
            .stats-src { min-width: 110px; font-weight: var(--font-medium); }
            .stats-items { color: var(--text-secondary); font-size: var(--text-sm); }
        `,
    ];

    constructor() {
        super();
        this._regionsCtl = this.useResource('geo/regions', { autoload: true });
        this._sourcesCtl = this.useOp('geo/sources');
        this._statsCtl = this.useOp('geo/stats');
        this._statusCtl = this.useOp('geo/import_status');
        this._runCtl = this.useOp('geo/import_run');
        this._cursorsCtl = this.useOp('geo/cursors');
        this._enrichCtl = this.useOp('geo/enrich');
        this._cursorResetCtl = this.useOp('geo/cursor_reset');
        this._enrichRetryCtl = this.useOp('geo/enrich_retry');
    }

    override connectedCallback(): void {
        super.connectedCallback();
        for (const ctl of [this._statusCtl, this._sourcesCtl, this._statsCtl, this._cursorsCtl]) {
            if (!ctl.lastResult && !ctl.busy) void ctl.run({});
        }
        if (!this._enrichCtl.lastResult && !this._enrichCtl.busy) {
            void this._enrichCtl.run({ limit: 50 });
        }
    }

    private _runImport(source: string): void {
        void this._runCtl.run({ source });
    }

    private async _resetCursor(item: GeoCursorItem): Promise<void> {
        const res = await this._cursorResetCtl.run({
            source: item.source,
            region: item.region,
        });
        if (res !== null) void this._cursorsCtl.run({});
    }

    private async _retryEnrich(itemId: number): Promise<void> {
        const res = await this._enrichRetryCtl.run({ item_id: itemId });
        if (res !== null) void this._enrichCtl.run({ limit: 50 });
    }

    private _openRegionEditor(region: GeoRegionItem | null): void {
        this.openModal('geo.region_editor', {
            region,
            onApply: () => void this._regionsCtl.load(),
        });
    }

    private async _removeRegion(region: GeoRegionItem): Promise<void> {
        const confirmed = await platformConfirm(
            this.t('sources.confirm_remove_region', { name: region.name }),
            {
                title: this.t('sources.remove'),
                variant: 'danger',
                confirmVariant: 'danger',
                confirmText: this.t('sources.remove'),
                cancelText: this.t('cancel', {}, 'common'),
            },
        );
        if (!confirmed) return;
        this._regionsCtl.remove(region.name);
    }

    private _statusPill(status: string) {
        const cls = status === 'done' || status === 'idle' ? '' : status === 'failed' ? 'err' : 'warn';
        return html`<span class="pill ${cls}">${status || '—'}</span>`;
    }

    private _renderImportCard() {
        const status = this._statusCtl.lastResult;
        const stats = this._statsCtl.lastResult;
        return html`
            <div class="card">
                <div class="card-head">
                    <div class="card-title">${this.t('sources.import_title')}</div>
                    <div class="card-actions">
                        <platform-button density="compact" variant="ghost" ?loading=${this._runCtl.busy} @click=${() => this._runImport('tiles')}>
                            <platform-icon name="download" size="14"></platform-icon>
                            ${this.t('sources.tiles_run')}
                        </platform-button>
                        <platform-button density="compact" variant="secondary" ?loading=${this._runCtl.busy} @click=${() => this._runImport('osm')}>
                            <platform-icon name="refresh" size="14"></platform-icon>
                            ${this.t('sources.import_run')}
                        </platform-button>
                    </div>
                </div>
                <table class="import-status">
                    <tbody>
                        <tr>
                            <td class="muted">${this.t('overview.generation')}</td>
                            <td><strong class="num">${status?.current_generation ?? '—'}</strong></td>
                        </tr>
                        <tr>
                            <td class="muted">${this.t('overview.status')}</td>
                            <td>${status ? this._statusPill(status.status) : '—'}${status?.source_name ? html` <span class="muted">${status.source_name}</span>` : ''}${status?.last_error ? html` <span class="err">${status.last_error}</span>` : ''}</td>
                        </tr>
                        <tr>
                            <td class="muted">${this.t('sources.totals')}</td>
                            <td class="num">${stats ? Object.entries(stats.totals).map(([k, v]) => `${k}: ${v}`).join(', ') : '—'}</td>
                        </tr>
                    </tbody>
                </table>
            </div>
        `;
    }

    private _renderSources(sources: GeoSourceItem[]) {
        return html`
            <div class="card">
                <div class="card-head"><div class="card-title">${this.t('sources.sources_title')}</div></div>
                <table class="records-table">
                    <thead>
                        <tr>
                            <th>${this.t('sources.col_name')}</th>
                            <th>${this.t('sources.col_kind')}</th>
                            <th>${this.t('sources.col_license')}</th>
                            <th>${this.t('sources.col_enabled')}</th>
                            <th></th>
                        </tr>
                    </thead>
                    <tbody>
                        ${sources.map((s) => html`
                            <tr>
                                <td data-label=${this.t('sources.col_name')}><div><strong>${s.name}</strong> <span class="muted">${s.title}</span></div></td>
                                <td data-label=${this.t('sources.col_kind')}>${s.kind}</td>
                                <td class="muted" data-label=${this.t('sources.col_license')}>${s.license}</td>
                                <td data-label=${this.t('sources.col_enabled')}><span class="pill ${s.enabled ? '' : 'off'}">${s.enabled ? this.t('sources.on') : this.t('sources.off')}</span></td>
                                <td class="record-controls">
                                    ${s.enabled && s.kind !== 'manual'
                                        ? html`<platform-button density="compact" variant="ghost" ?loading=${this._runCtl.busy} @click=${() => this._runImport(s.name)}>
                                              <platform-icon name="play" size="14"></platform-icon>
                                              ${this.t('sources.run_source')}
                                          </platform-button>`
                                        : ''}
                                </td>
                            </tr>
                        `)}
                    </tbody>
                </table>
            </div>
        `;
    }

    private _renderCursors(items: GeoCursorItem[]) {
        return html`
            <div class="card">
                <div class="card-head"><div class="card-title">${this.t('sources.cursors_title')}</div></div>
                ${items.length === 0
                    ? html`<div class="empty">${this.t('sources.cursors_empty')}</div>`
                    : html`
                          <table class="records-table">
                              <thead>
                                  <tr>
                                      <th>${this.t('sources.col_name')}</th>
                                      <th>${this.t('sources.col_region')}</th>
                                      <th>${this.t('sources.col_cursor')}</th>
                                      <th>${this.t('sources.col_status')}</th>
                                      <th>${this.t('sources.col_done')}</th>
                                      <th>${this.t('sources.col_updated')}</th>
                                      <th></th>
                                  </tr>
                              </thead>
                              <tbody>
                                  ${items.map((c) => html`
                                      <tr>
                                          <td data-label=${this.t('sources.col_name')}><strong>${c.source}</strong></td>
                                          <td data-label=${this.t('sources.col_region')}>${c.region}</td>
                                          <td class="muted num" data-label=${this.t('sources.col_cursor')}>${c.cursor}</td>
                                          <td data-label=${this.t('sources.col_status')}>${this._statusPill(c.status)}</td>
                                          <td class="num" data-label=${this.t('sources.col_done')}>${c.rows_done}</td>
                                          <td class="muted" data-label=${this.t('sources.col_updated')}>${c.updated_at?.slice(0, 16).replace('T', ' ') ?? '—'}</td>
                                          <td class="record-controls">
                                              <button
                                                  class="icon-btn"
                                                  title=${this.t('sources.cursor_reset')}
                                                  ?disabled=${this._cursorResetCtl.busy}
                                                  @click=${() => this._resetCursor(c)}
                                              ><platform-icon name="refresh" size="14"></platform-icon></button>
                                          </td>
                                      </tr>
                                      ${c.last_error
                                          ? html`<tr><td colspan="7" class="err">${c.last_error}</td></tr>`
                                          : ''}
                                  `)}
                              </tbody>
                          </table>
                      `}
            </div>
        `;
    }

    private _renderEnrich() {
        const res = this._enrichCtl.lastResult;
        const items = res?.items ?? [];
        return html`
            <div class="card">
                <div class="card-head">
                    <div class="card-title">${this.t('sources.enrich_title')}</div>
                    <div class="card-actions">
                        ${(res?.pending ?? 0) > 0
                            ? html`<span class="pill warn">${this.t('sources.enrich_pending', { count: res?.pending ?? 0 })}</span>`
                            : ''}
                        <platform-button density="compact" variant="ghost" ?loading=${this._runCtl.busy} @click=${() => this._runImport('enrich')}>
                            <platform-icon name="play" size="14"></platform-icon>
                            ${this.t('sources.enrich_run')}
                        </platform-button>
                    </div>
                </div>
                ${items.length === 0
                    ? html`<div class="empty">${this.t('sources.enrich_empty')}</div>`
                    : html`
                          <table class="records-table">
                              <thead>
                                  <tr>
                                      <th>${this.t('sources.col_kind_label')}</th>
                                      <th>${this.t('sources.col_status')}</th>
                                      <th>${this.t('sources.col_attempts')}</th>
                                      <th>${this.t('sources.col_created')}</th>
                                      <th></th>
                                  </tr>
                              </thead>
                              <tbody>
                                  ${items.map((item) => html`
                                      <tr>
                                          <td data-label=${this.t('sources.col_kind_label')}><strong>${item.kind}</strong></td>
                                          <td data-label=${this.t('sources.col_status')}>${this._statusPill(item.status)}</td>
                                          <td class="num" data-label=${this.t('sources.col_attempts')}>${item.attempts}</td>
                                          <td class="muted" data-label=${this.t('sources.col_created')}>${item.created_at.slice(0, 16).replace('T', ' ')}</td>
                                          <td class="record-controls">
                                              ${item.status === 'failed'
                                                  ? html`<button
                                                        class="icon-btn"
                                                        title=${this.t('sources.enrich_retry')}
                                                        ?disabled=${this._enrichRetryCtl.busy}
                                                        @click=${() => this._retryEnrich(item.geo_enrich_item_id)}
                                                    ><platform-icon name="refresh" size="14"></platform-icon></button>`
                                                  : ''}
                                          </td>
                                      </tr>
                                      ${item.last_error
                                          ? html`<tr><td colspan="5" class="err">${item.last_error}</td></tr>`
                                          : ''}
                                  `)}
                              </tbody>
                          </table>
                      `}
            </div>
        `;
    }

    private _renderStats(rows: GeoStatsRow[]) {
        const bySource = new Map<string, GeoStatsRow[]>();
        for (const row of rows) {
            const list = bySource.get(row.source) ?? [];
            list.push(row);
            bySource.set(row.source, list);
        }
        return html`
            <div class="card">
                <div class="card-head"><div class="card-title">${this.t('sources.stats_title')}</div></div>
                ${bySource.size === 0
                    ? html`<div class="empty">${this.t('sources.stats_empty')}</div>`
                    : html`<div class="stats-grid">
                          ${[...bySource.entries()].map(([source, items]) => html`
                              <div class="stats-row">
                                  <span class="stats-src">${source}</span>
                                  <span class="stats-items num">${items.map((r) => `${r.region}/${r.entity}: ${r.rows}`).join(' · ')}</span>
                              </div>
                          `)}
                      </div>`}
            </div>
        `;
    }

    private _renderRegions(items: readonly GeoRegionItem[]) {
        return html`
            <div class="card">
                <div class="card-head">
                    <div class="card-title">${this.t('sources.regions_title')}</div>
                    <platform-button density="compact" variant="secondary" @click=${() => this._openRegionEditor(null)}>
                        <platform-icon name="plus" size="14"></platform-icon>
                        ${this.t('sources.add_region')}
                    </platform-button>
                </div>
                <table class="records-table">
                    <thead>
                        <tr>
                            <th>${this.t('sources.col_name')}</th>
                            <th>${this.t('sources.col_kind')}</th>
                            <th>${this.t('sources.col_rows')}</th>
                            <th>${this.t('sources.col_imported')}</th>
                            <th>${this.t('sources.col_enabled')}</th>
                            <th></th>
                        </tr>
                    </thead>
                    <tbody>
                        ${items.map((item) => html`
                            <tr>
                                <td data-label=${this.t('sources.col_name')}><div><strong>${item.name}</strong> <span class="muted">${item.title}</span></div></td>
                                <td data-label=${this.t('sources.col_kind')}>${this.t(`sources.kind_${item.kind}`)}</td>
                                <td class="num" data-label=${this.t('sources.col_rows')}>${(item.addresses ?? 0) + (item.edges ?? 0)}</td>
                                <td class="muted" data-label=${this.t('sources.col_imported')}>${formatPlatformDate(item.last_imported_at, this.platformLocale)}</td>
                                <td data-label=${this.t('sources.col_enabled')}><span class="pill ${item.enabled ? '' : 'off'}">${item.enabled ? this.t('sources.on') : this.t('sources.off')}</span></td>
                                <td class="record-controls">
                                    <div class="row-actions">
                                        <button class="icon-btn" title=${this.t('sources.edit')} @click=${() => this._openRegionEditor(item)}>
                                            <platform-icon name="edit" size="14"></platform-icon>
                                        </button>
                                        <button class="icon-btn danger" title=${this.t('sources.remove')} @click=${() => this._removeRegion(item)}>
                                            <platform-icon name="trash" size="14"></platform-icon>
                                        </button>
                                    </div>
                                </td>
                            </tr>
                        `)}
                    </tbody>
                </table>
            </div>
        `;
    }

    override render() {
        const stats = this._statsCtl.lastResult;
        const sources = this._sourcesCtl.lastResult?.items ?? [];
        const cursors = this._cursorsCtl.lastResult?.items ?? [];
        return html`
            <page-header
                dense
                title=${this.t('sources.header_title')}
            ></page-header>
            <div class="grid">
                ${this._renderImportCard()}
                ${this._renderSources(sources)}
                ${this._renderCursors(cursors)}
                ${this._renderEnrich()}
                ${this._renderStats(stats?.rows ?? [])}
                ${this._renderRegions(this._regionsCtl.items)}
            </div>
        `;
    }
}

customElements.define('geo-sources-page', GeoSourcesPage);
