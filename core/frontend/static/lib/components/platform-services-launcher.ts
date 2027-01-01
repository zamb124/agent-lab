/**
 * platform-services-launcher — сетка быстрого запуска продуктов платформы.
 * Каталог: platform-services-catalog. Навигация: build-service-entry-url.
 * Сервис с `featured: true` идёт первым hero-плиткой во всю ширину сетки.
 */

import { responsiveColumns } from '../styles/shared/grid.styles.js';
import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import './platform-icon.js';
import { repeat } from 'lit/directives/repeat.js';
import { surfaceActionStyles } from '../styles/shared/button.styles.js';
import { PLATFORM_SERVICES, serviceLogoSrc } from '../utils/platform-services-catalog.js';
import type { PlatformServiceEntry } from '../utils/platform-services-catalog.js';
import type { SelectController } from '../events/select-controller.js';
import { isStandaloneOrNativeAppShell, openUrlSameWindowOrTab } from '../utils/native-app-shell.js';
import { buildServiceEntryUrl, currentServiceId } from '../utils/build-service-entry-url.js';

const SYSTEM_ONLY_SERVICE_IDS = new Set(['grafana']);

export function launchFromSwitcher(event: CustomEvent<{ serviceId: string }>, close: () => void): void {
    event.stopPropagation();
    const entry = PLATFORM_SERVICES.find(service => service.id === event.detail?.serviceId);
    if (!entry) throw new Error('Unknown service in launcher');
    const url = buildServiceEntryUrl(entry.id);
    close();
    openUrlSameWindowOrTab(url);
}

export class PlatformServicesLauncher extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        /** menu | page | compact | catalog */
        layout: { type: String, reflect: true },
        /** default: сам переход; event-only: только service-launch (модалка). */
        navigateMode: { type: String, attribute: 'navigate-mode' },
        healthByServiceId: { type: Object, attribute: 'health-by-service-id' },
        disabledById: { type: Object, attribute: 'disabled-by-id' },
        /** Непустой массив id из каталога — только эти плитки, в заданном порядке. */
        includeServiceIds: { type: Array, attribute: false },
    };
    declare layout: string;
    declare navigateMode: string;
    declare healthByServiceId: Record<string, string> | null;
    declare disabledById: Record<string, boolean> | null;
    declare includeServiceIds: string[] | null;

    private _activeCompanyId: SelectController<string | null>;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        surfaceActionStyles,
        css`
            :host {
                display: block;
                container: services / inline-size;
                min-width: 0;
                max-width: 100%;
                box-sizing: border-box;
            }

            .catalog-item {
                position: relative;
                display: grid;
                min-width: 0;
            }
            .catalog-info, .description { display: none; }
            @container services (min-width: 34rem) {
                :host([layout="catalog"]) .grid {
                    gap: var(--space-3);
                }
                .catalog-item .tile {
                    display: grid;
                    grid-template-columns: auto minmax(0, 1fr);
                    grid-template-rows: auto 1fr;
                    gap: var(--space-2) var(--space-3);
                    padding: var(--space-4);
                    background: var(--bg-primary);
                    border: 1px solid var(--border-subtle);
                    text-align: start;
                }
                .catalog-item .tile:hover, .catalog-item:has(.catalog-info:hover) .tile {
                    border-color: var(--glass-border-strong);
                    background: var(--glass-tint-subtle);
                }
                .catalog-item .tile:active { background: var(--glass-tint-medium); }
                .catalog-item .label {
                    display: block;
                    font-size: var(--text-lg);
                    overflow: visible;
                    padding-inline-end: var(--space-6);
                }
                .catalog-item .description {
                    display: block;
                    grid-column: 1 / -1;
                    align-self: start;
                    font-size: var(--text-sm);
                    line-height: var(--leading-normal);
                    color: var(--text-secondary);
                }
                .catalog-info {
                    position: absolute;
                    top: var(--space-2);
                    right: var(--space-2);
                    display: grid;
                    place-items: center;
                    background: transparent;
                    color: var(--text-secondary);
                    width: var(--control-min-tap-target);
                    height: var(--control-min-tap-target);
                    padding: 0;
                    border: none;
                    border-radius: var(--radius-full);
                    cursor: pointer;
                }
                .catalog-info:hover { color: var(--text-primary); background: var(--glass-tint-medium); }
                .catalog-info:focus-visible { outline: var(--focus-outline); }
            }
            .grid {
                display: grid;
                grid-template-columns: repeat(3, minmax(0, 1fr));
                gap: var(--space-2);
                min-width: 0;
                width: 100%;
            }
            .tile {
                min-width: 0;
                overflow-wrap: anywhere;
                display: flex;
                flex-direction: column;
                align-items: center;
                gap: var(--space-2);
                text-align: center;
                text-decoration: none;
                color: inherit;
                padding: var(--space-2);
                border-radius: var(--radius-xl);
                transition: var(--motion-transition-colors);
                border: 1px solid transparent;
                background: transparent;
                font: inherit;
                cursor: pointer;
                box-sizing: border-box;
            }
            .icon-wrap {
                position: relative;
                contain: size;
                width: 56px;
                border-radius: var(--radius-brand);
                box-shadow: var(--platform-btn-edge);
                flex-shrink: 0;
                max-width: 100%;
                aspect-ratio: 1;
                box-sizing: border-box;
            }
            [data-service-id="frontend"] .icon-wrap,
            .tile:enabled:active .icon-wrap,
            a.tile:active .icon-wrap,
            .tile:disabled .icon-wrap {
                box-shadow: none;
            }
            .icon-wrap img {
                display: block;
                width: 100%;
                height: 100%;
                object-fit: contain;
            }
            [data-service-id="frontend"] .icon-wrap, [data-service-id="grafana"] .icon-wrap {
                padding: var(--space-1);
                background: var(--bg-surface);
            }
            .health-dot {
                position: absolute;
                top: calc(-1 * var(--space-1));
                right: calc(-1 * var(--space-1));
                box-sizing: border-box;
                width: 14px;
                height: 14px;
                border-radius: var(--radius-full);
                background: var(--success);
                border: 2px solid var(--bg-primary);
            }
            .health-dot.down {
                display: grid;
                place-items: center;
                width: 18px;
                height: 18px;
                background: var(--error);
                color: var(--bg-surface);
            }
            .health-dot.down::before {
                content: '';
                width: 60%;
                height: 2px;
                background: currentColor;
                border-radius: var(--radius-full);
            }
            .label {
                font-size: var(--text-xs);
                font-weight: var(--font-semibold);
                color: var(--text-primary);
                line-height: 1.25;
                max-width: 100%;
                overflow: hidden;
                display: -webkit-box;
                -webkit-line-clamp: 2;
                -webkit-box-orient: vertical;
            }
            .hero-tile {
                grid-column: 1 / -1;
                flex-direction: row;
                gap: var(--space-3);
                padding: var(--space-3);
                text-align: start;
                background: var(--glass-tint-subtle);
                border-color: var(--border-subtle);
            }
            .hero-text {
                display: grid;
                flex: 1;
                min-width: 0;
                gap: var(--space-1);
            }
            .hero-text .label { font-size: var(--text-base); }
            .hero-tagline, .description {
                font-size: var(--text-sm);
                line-height: 1.35;
                color: var(--text-secondary);
                text-wrap: pretty;
            }
            .hero-arrow { flex: none; color: var(--text-tertiary); }
            .tile[aria-current] {
                background: var(--accent-subtle);
                border-color: color-mix(in srgb, var(--accent) 25%, transparent);
            }
            .tile[aria-current] .label { color: var(--accent); }
            .current {
                position: absolute;
                inset-block-end: -3px;
                inset-inline-end: -3px;
                display: grid;
                place-items: center;
                width: 18px;
                height: 18px;
                border-radius: var(--radius-full);
                background: var(--accent);
                color: var(--text-on-accent);
                box-shadow: 0 0 0 2px var(--accent-subtle);
            }
            @container services (max-width: 33.99rem) {
                .tile:not(.hero-tile) { padding-inline: var(--space-1); }
                .label { font-size: var(--text-sm); }
                .tile .icon-wrap { width: var(--space-12); }
            }
            @container services (max-width: 19rem) {
                .grid { gap: var(--space-1); }
                .tile:not(.hero-tile) { gap: var(--space-1); }
            }
            @container services (min-width: 34rem) {
                :host([layout="catalog"]) .grid,
                :host([layout="page"]) .grid {
                    ${responsiveColumns('auto-fit', 16, 'rem')}
                }
                :host([layout="page"]) .tile:not(.hero-tile) {
                    display: grid;
                    grid-template-columns: auto minmax(0, 1fr);
                    align-content: center;
                    gap: var(--space-1) var(--space-3);
                    padding: var(--space-3);
                    text-align: start;
                }
                :host([layout="page"]) .tile .icon-wrap {
                    grid-row: span 2;
                    width: var(--space-12);
                }
                :host([layout="page"]) .tile .label { font-size: var(--text-base); }
                :host([layout="page"]) .description { display: block; }
            }
            .tile:disabled {
                box-shadow: none;
                cursor: not-allowed;
                opacity: 0.72;
            }
        `,
    ];

    constructor() {
        super();
        this.layout = 'page';
        this.navigateMode = 'default';
        this.healthByServiceId = null;
        this.disabledById = null;
        this.includeServiceIds = null;
        this._activeCompanyId = this.select((s) => s.auth.activeCompanyId);
    }

    _servicesToRender(): readonly PlatformServiceEntry[] {
        const activeCompanyId = this._activeCompanyId.value;
        const isSystemCompany = activeCompanyId === 'system';
        const ids = this.includeServiceIds;
        if (Array.isArray(ids) && ids.length > 0) {
            return ids.map((id: string) => {
                const s = PLATFORM_SERVICES.find((x) => x.id === id);
                if (!s) {
                    throw new Error(`platform-services-launcher: unknown service id "${id}"`);
                }
                return s;
            }).filter((s) => isSystemCompany || !SYSTEM_ONLY_SERVICE_IDS.has(s.id));
        }
        return PLATFORM_SERVICES.filter((s) => isSystemCompany || !SYSTEM_ONLY_SERVICE_IDS.has(s.id));
    }

    _healthForItem(id: string): string {
        const m = this.healthByServiceId;
        if (m && typeof m === 'object' && typeof m[id] === 'string') {
            return m[id];
        }
        return 'unknown';
    }

    _disabledForItem(id: string): boolean {
        const m = this.disabledById;
        if (m && typeof m === 'object' && typeof m[id] === 'boolean') {
            return m[id];
        }
        return false;
    }

    _navigate(serviceId: string): void {
        if (this.navigateMode === 'event-only') {
            this.emit('service-launch', { serviceId });
            return;
        }
        const url = buildServiceEntryUrl(serviceId);
        openUrlSameWindowOrTab(url);
    }

    _onTileClick(e: Event, serviceId: string): void {
        e.preventDefault();
        e.stopPropagation();
        if (this._disabledForItem(serviceId) || (SYSTEM_ONLY_SERVICE_IDS.has(serviceId) && this._activeCompanyId.value !== 'system')) {
            return;
        }
        this._navigate(serviceId);
    }

    private _renderService(svc: PlatformServiceEntry): TemplateResult {
        const tile = this._renderTile(svc);
        if (this.layout !== 'catalog') return tile;
        const product = svc.productKey;
        const info = this.t('service_launcher.about', { name: this.t(svc.nameKey) });
        return html`
            <div class="catalog-item">
                ${tile}
                ${product && !this._disabledForItem(svc.id) ? html`
                    <button class="catalog-info" type="button" aria-label=${info} title=${info}
                        @click=${() => this.emit('product-info', { product })}>
                        <platform-icon name="info" size="17"></platform-icon>
                    </button>
                ` : nothing}
            </div>
        `;
    }

    _renderTile(svc: PlatformServiceEntry): TemplateResult {
        const id = svc.id;
        const disabled = this._disabledForItem(id);
        const healthState = this._healthForItem(id);
        const healthLabel = healthState === 'healthy' ? this.t('service_launcher.online')
            : healthState === 'unhealthy' ? this.t('service_launcher.offline') : nothing;
        const title = this.t(svc.nameKey, null, 'platform');
        const featured = this.layout !== 'catalog' && (svc.featured || (this.layout === 'menu' && svc.entryPath));
        const current = this.layout !== 'catalog' && id === currentServiceId() ? 'true' : nothing;
        const tileClass = featured ? 'tile surface-action hero-tile' : 'tile surface-action';
        const iconBlock = html`
            <div class="icon-wrap">
                <img src=${serviceLogoSrc(svc.id)} alt="" />
                ${current === nothing ? nothing : html`
                    <span class="current" aria-hidden="true"><platform-icon name="check" size="13"></platform-icon></span>
                `}
                ${healthLabel === nothing ? nothing : html`
                    <span class=${healthState === 'healthy' ? 'health-dot' : 'health-dot down'}
                        aria-hidden="true" title=${healthLabel}></span>
                `}
            </div>
        `;
        const description = this.t(svc.nameKey.replace(/\.name$/, '.menu_description'), null, 'platform');
        const inner = featured
            ? html`
                ${iconBlock}
                <span class="hero-text">
                    <span class="label">${title}</span>
                    <span class="hero-tagline">${description}</span>
                </span>
                <platform-icon class="hero-arrow" name="chevron-right" size="20"></platform-icon>
            `
            : html`
                ${iconBlock}
                <span class="label">${title}</span>
                ${this.layout === 'catalog' || this.layout === 'page'
                    ? html`<span class="description">${description}</span>` : nothing}
            `;
        if (disabled || this.navigateMode === 'event-only') {
            return html`
                <button
                    type="button"
                    ?disabled=${disabled}
                    class=${tileClass}
                    data-service-id=${id}
                    aria-current=${current}
                    aria-description=${healthLabel}
                    aria-label=${title}
                    @click=${(e: Event) => this._onTileClick(e, id)}
                >
                    ${inner}
                </button>
            `;
        }
        const href = buildServiceEntryUrl(id);
        return html`
            <a
                class=${tileClass}
                data-service-id=${id}
                href=${href}
                aria-current=${current}
                aria-label=${title}
                aria-description=${healthLabel}
                @click=${(e: Event) => {
                    e.stopPropagation();
                    if (isStandaloneOrNativeAppShell()) {
                        this._onTileClick(e, id);
                    }
                }}
            >
                ${inner}
            </a>
        `;
    }

    override render(): TemplateResult {
        const rows = this._servicesToRender();
        const rank = (svc: PlatformServiceEntry) => svc.featured ? -1 : Number(this.layout === 'menu' && !!svc.entryPath);
        const ordered = [...rows].sort((a, b) => rank(a) - rank(b));
        return html`
            <div class="grid" part="grid">
                ${repeat(ordered, (svc) => svc.id, (svc) => this._renderService(svc))}
            </div>
        `;
    }
}

customElements.define('platform-services-launcher', PlatformServicesLauncher);
