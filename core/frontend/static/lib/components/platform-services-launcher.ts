/**
 * platform-services-launcher — сетка быстрого запуска продуктов платформы.
 * Каталог: platform-services-catalog. Навигация: build-service-entry-url.
 * Сервис с `featured: true` идёт первым hero-плиткой во всю ширину сетки.
 */

import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import './platform-icon.js';
import { repeat } from 'lit/directives/repeat.js';
import { surfaceActionStyles } from '../styles/shared/button.styles.js';
import { PLATFORM_SERVICES } from '../utils/platform-services-catalog.js';
import type { PlatformServiceEntry } from '../utils/platform-services-catalog.js';
import type { SelectController } from '../events/select-controller.js';
import { isStandaloneOrNativeAppShell, openUrlSameWindowOrTab } from '../utils/native-app-shell.js';
import { buildServiceEntryUrl } from '../utils/build-service-entry-url.js';

const HEALTH_DOT: Readonly<Record<string, string>> = {
    healthy: 'var(--success)',
    unhealthy: 'var(--error)',
    loading: 'var(--text-tertiary)',
};
const SYSTEM_ONLY_SERVICE_IDS = new Set(['grafana']);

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
                min-width: 0;
                max-width: 100%;
                box-sizing: border-box;
            }
            :host([layout="catalog"]) { container: services / inline-size; }
            .catalog-item {
                position: relative;
                display: grid;
                min-width: 0;
            }
            .catalog-info, .description { display: none; }
            :host([layout="catalog"]) .icon-wrap {
                width: 3.5rem;
                border-radius: var(--radius-xl);
            }
            @container services (min-width: 34rem) {
                :host([layout="catalog"]) .grid {
                    grid-template-columns: repeat(auto-fit, minmax(min(100%, 16rem), 1fr));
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
            :host([layout="page"]) .grid {
                gap: var(--space-3);
            }
            @media (min-width: 900px) {
                :host([layout="page"]) .grid {
                    grid-template-columns: repeat(4, minmax(0, 1fr));
                }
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
                width: 64px;
                border-radius: var(--radius-2xl);
                background: linear-gradient(
                    145deg,
                    color-mix(in srgb, var(--brand-from) 35%, var(--glass-solid-medium)) 0%,
                    color-mix(in srgb, var(--brand-to) 28%, var(--glass-solid-medium)) 100%
                );
                border: 1px solid var(--glass-border-medium);
                box-shadow: var(--platform-btn-edge);
                flex-shrink: 0;
                max-width: 100%;
                aspect-ratio: 1;
                box-sizing: border-box;
            }
            .hero-tile .icon-wrap,
            .tile:enabled:active .icon-wrap,
            a.tile:active .icon-wrap,
            .tile:disabled .icon-wrap {
                box-shadow: none;
            }
            :host([layout="menu"]) .icon-wrap,
            :host([layout="compact"]) .icon-wrap {
                width: 56px;
            }
            .icon-wrap img {
                position: absolute;
                inset: var(--space-2);
                width: calc(100% - 2 * var(--space-2));
                height: calc(100% - 2 * var(--space-2));
                object-fit: contain;
            }
            .health-dot {
                position: absolute;
                z-index: 1;
                top: 4px;
                right: 4px;
                width: 10px;
                height: 10px;
                border-radius: 50%;
                background: var(--health-dot-color);
                border: 2px solid var(--glass-solid-medium);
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
            /* Featured — сервис «над продуктами»: hero-плитка на всю ширину
               сетки с brand-градиентом, увеличенной иконкой и теглайном. */
            .hero-tile {
                grid-column: 1 / -1;
                flex-direction: row;
                gap: var(--space-3);
                padding: var(--space-3) var(--space-4);
                text-align: left;
                border-radius: var(--radius-2xl);
                border: 1px solid color-mix(in srgb, var(--brand-from) 32%, var(--glass-border-medium));
                background: linear-gradient(
                    120deg,
                    color-mix(in srgb, var(--brand-from) 20%, transparent) 0%,
                    color-mix(in srgb, var(--brand-to) 12%, transparent) 55%,
                    color-mix(in srgb, var(--glass-solid-medium) 55%, transparent) 100%
                );
                box-shadow: var(--platform-btn-edge);
            }
            .hero-text {
                display: flex;
                flex-direction: column;
                gap: 2px;
                min-width: 0;
                flex: 1;
            }
            .hero-tagline {
                font-size: var(--text-xs);
                color: var(--text-secondary);
                line-height: 1.3;
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }
            .hero-arrow {
                flex-shrink: 0;
                color: var(--text-tertiary);
            }
            :host([layout="page"]) .hero-tile .icon-wrap {
                width: 72px;
            }
            @media (max-width: 600px) {
                :host([layout="page"]) .grid { gap: var(--space-2); }
                .tile:not(.hero-tile) { padding-inline: var(--space-1); }
                .label { font-size: var(--text-sm); }
                .hero-tagline {
                    white-space: normal;
                    text-wrap: pretty;
                }
                .hero-tile { padding: var(--space-3); }
                :host([layout="page"]) .hero-tile .icon-wrap {
                    width: 56px;
                }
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
        const showDot = healthState === 'healthy' || healthState === 'unhealthy';
        const mapped = HEALTH_DOT[healthState];
        const dotColor = mapped === undefined ? 'var(--text-tertiary)' : mapped;
        const brandStyle = `--brand-from: ${svc.brandFrom}; --brand-to: ${svc.brandTo}; --health-dot-color: ${dotColor};`;
        const title = this.t(svc.nameKey, null, 'platform');
        const featured = this.layout !== 'catalog' && svc.featured === true;
        const tileClass = featured ? 'tile surface-action hero-tile' : 'tile surface-action';
        const iconBlock = html`
            <div class="icon-wrap">
                ${showDot ? html`<span class="health-dot" aria-hidden="true"></span>` : nothing}
                <img src=${svc.logoSrc} alt="" />
            </div>
        `;
        const taglineKey = svc.taglineKey;
        const inner = featured
            ? html`
                ${iconBlock}
                <span class="hero-text">
                    <span class="label">${title}</span>
                    ${taglineKey === undefined
                        ? nothing
                        : html`<span class="hero-tagline">${this.t(taglineKey, null, 'platform')}</span>`}
                </span>
                <platform-icon class="hero-arrow" name="chevron-right" size="20"></platform-icon>
            `
            : html`
                ${iconBlock}
                <span class="label">${title}</span>
                ${this.layout === 'catalog' ? html`
                    <span class="description">${this.t(svc.nameKey.replace(/\.name$/, '.menu_description'))}</span>
                ` : nothing}
            `;
        if (disabled || this.navigateMode === 'event-only') {
            return html`
                <button
                    type="button"
                    ?disabled=${disabled}
                    class=${tileClass}
                    data-service-id=${id}
                    style=${brandStyle}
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
                aria-label=${title}
                style=${brandStyle}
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
        const featured = rows.filter((s) => s.featured === true);
        const regular = rows.filter((s) => s.featured !== true);
        return html`
            <div class="grid" part="grid">
                ${repeat(featured, (svc) => svc.id, (svc) => this._renderService(svc))}
                ${repeat(regular, (svc) => svc.id, (svc) => this._renderService(svc))}
            </div>
        `;
    }
}

customElements.define('platform-services-launcher', PlatformServicesLauncher);
