/**
 * GeoOverviewPage — карта канонических слоёв Geo.
 *
 * `<platform-map>` рисует фичи из `geo/layers/features` по рамке и зуму,
 * контрол слоёв переключает видимость через slice `geo/map`.
 * Строка статуса — поколение импорта (`geo/import/status`).
 */

import { html, css, nothing } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import type { OpControllerOf } from '@platform/lib/base/use-resource.js';
import type { geoImportStatusOp } from '@platform/lib/events/resources/geo-coverage.resource.js';
import '@platform/lib/components/platform-map.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-button.js';

export class GeoOverviewPage extends PlatformPage {
    static i18nNamespace = 'geo';

    private _statusCtl: OpControllerOf<typeof geoImportStatusOp>;

    constructor() {
        super();
        this._statusCtl = this.useOp('geo/import_status');
    }

    static override styles = [
        PlatformPage.styles,
        css`
            :host { display: flex; flex-direction: column; height: 100%; }
            .map-wrap {
                position: relative;
                flex: 1;
                min-height: 0;
                display: flex;
            }
            platform-map { flex: 1; min-height: 0; }
            .map-status {
                position: absolute;
                top: calc(var(--space-3) + var(--platform-bottom-nav-tap-target) + var(--space-2));
                left: var(--space-3);
                z-index: 6;
                display: flex;
                gap: var(--space-4);
                flex-wrap: wrap;
                padding: var(--space-2) var(--space-4);
                background: var(--glass-solid-medium);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-md);
                color: var(--text-tertiary);
                font-size: var(--text-xs);
                pointer-events: none;
            }
            .map-status strong { color: var(--text-primary); font-weight: var(--font-semibold); }
            @media (max-width: 767px) {
                .map-wrap { flex-direction: column; gap: var(--space-2); }
                .map-status {
                    position: static;
                    display: grid;
                    grid-auto-flow: column;
                    grid-auto-columns: minmax(0, 1fr);
                    gap: var(--space-2);
                    padding: var(--space-2);
                    text-align: center;
                    overflow-wrap: anywhere;
                }
                .map-status strong { display: block; font-variant-numeric: tabular-nums; }
            }
        `,
    ];

    override connectedCallback(): void {
        super.connectedCallback();
        if (!this._statusCtl.lastResult && !this._statusCtl.busy) {
            void this._statusCtl.run({});
        }
    }

    private _statusLabel(status: unknown): string {
        if (typeof status !== 'string' || status.length === 0) return '—';
        return this.t(`overview.status_${status}`);
    }

    override render() {
        const status = this._statusCtl.lastResult;
        return html`
            <page-header
                title=${this.t('overview.header_title')}
            >
                <platform-button slot="actions" variant="secondary" @click=${() => this.navigate('map_lab')}>
                    ${this.t('routes.map_lab')}
                </platform-button>
            </page-header>
            <div class="map-wrap">
            <platform-map
                .config=${{
                    scheme: 'platform',
                    interactive: true,
                    controls: {
                        zoom: true,
                        layers: true,
                        locate: true,
                        search: true,
                        ruler: true,
                        fit: true,
                        fullscreen: true,
                        scale: true,
                    },
                    layers: { fetch: true },
                    featureCards: { hover: true, click: true },
                    search: { limit: 7 },
                    contextMenu: true,
                    statusBar: true,
                }}
            ></platform-map>
            ${status ? html`<div class="map-status">
                <span>${this.t('overview.generation')} <strong>${status.current_generation}</strong></span>
                <span>${this.t('overview.status')} <strong>${this._statusLabel(status.status)}</strong></span>
                ${status.rows_addresses !== undefined && status.rows_edges !== undefined ? html`
                    <span>${this.t('overview.rows')} <strong>${(status.rows_addresses + status.rows_edges).toLocaleString()}</strong></span>
                ` : nothing}
            </div>` : nothing}
            </div>
        `;
    }
}

customElements.define('geo-overview-page', GeoOverviewPage);
