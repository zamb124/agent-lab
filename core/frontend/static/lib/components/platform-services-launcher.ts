/**
 * platform-services-launcher — сетка быстрого запуска продуктов платформы.
 * Каталог: platform-services-catalog. Навигация: build-service-entry-url.
 * Сервис с `featured: true` идёт первым hero-плиткой во всю ширину сетки.
 */

import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import './platform-icon.js';
import { PLATFORM_SERVICES } from '../utils/platform-services-catalog.js';
import type { PlatformServiceEntry } from '../utils/platform-services-catalog.js';
import type { SelectController } from '../events/select-controller.js';
import { buildServiceEntryUrl, isStandalonePwaMode } from '../utils/build-service-entry-url.js';

const HEALTH_DOT: Readonly<Record<string, string>> = {
    healthy: 'var(--success)',
    unhealthy: 'var(--error)',
    loading: 'var(--text-tertiary)',
};
const SYSTEM_ONLY_SERVICE_IDS = new Set(['grafana', 'litserve']);

export class PlatformServicesLauncher extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        /** menu | page | compact */
        layout: { type: String },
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
        css`
            :host {
                display: block;
                min-width: 0;
                max-width: 100%;
                box-sizing: border-box;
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
                transition:
                    transform var(--motion-duration-layout) var(--motion-ease-standard),
                    box-shadow var(--motion-duration-layout) var(--motion-ease-standard),
                    background var(--motion-duration-layout) var(--motion-ease-standard);
                border: none;
                background: transparent;
                font: inherit;
                cursor: pointer;
                box-sizing: border-box;
            }
            a.tile {
                text-decoration: none;
            }
            @media (hover: hover) {
                a.tile:not(:active):hover,
                button.tile:not(:active):hover {
                    transform: translateY(-4px);
                    background: color-mix(in srgb, var(--glass-solid-medium) 65%, transparent);
                    box-shadow:
                        0 1px 0 0 color-mix(in srgb, var(--text-primary) 12%, transparent),
                        0 8px 20px -4px color-mix(in srgb, var(--text-primary) 18%, transparent),
                        0 16px 40px -12px color-mix(in srgb, var(--accent) 25%, transparent);
                }
            }
            a.tile:active,
            button.tile:active {
                transform: scale(0.97) translateY(0);
            }
            .icon-wrap {
                position: relative;
                width: 64px;
                height: 64px;
                border-radius: var(--radius-2xl);
                background: linear-gradient(
                    145deg,
                    color-mix(in srgb, var(--brand-from) 35%, var(--glass-solid-medium)) 0%,
                    color-mix(in srgb, var(--brand-to) 28%, var(--glass-solid-medium)) 100%
                );
                border: 1px solid var(--glass-border-medium);
                box-shadow: var(--glass-shadow-medium);
                display: flex;
                align-items: center;
                justify-content: center;
                padding: var(--space-2);
                transition:
                    transform var(--motion-duration-layout) var(--motion-ease-standard),
                    box-shadow var(--motion-duration-layout) var(--motion-ease-standard),
                    border-color var(--motion-duration-layout) var(--motion-ease-standard);
            }
            @media (hover: hover) {
                a.tile:not(:active):hover .icon-wrap,
                button.tile:not(:active):hover .icon-wrap {
                    transform: translateY(-2px) scale(1.04);
                    border-color: color-mix(in srgb, var(--brand-from) 40%, var(--glass-border-medium));
                    box-shadow:
                        var(--glass-inner-glow-medium),
                        0 1px 2px color-mix(in srgb, var(--text-primary) 12%, transparent),
                        0 6px 14px -2px color-mix(in srgb, var(--text-primary) 20%, transparent),
                        0 12px 28px -8px color-mix(in srgb, var(--brand-from) 35%, transparent);
                }
            }
            a.tile:focus-visible,
            button.tile:focus-visible {
                outline: 2px solid var(--accent);
                outline-offset: 3px;
            }
            a.tile:focus-visible:not(:active),
            button.tile:focus-visible:not(:active) {
                transform: translateY(-2px);
                background: color-mix(in srgb, var(--glass-solid-medium) 55%, transparent);
            }
            a.tile:focus-visible:not(:active) .icon-wrap,
            button.tile:focus-visible:not(:active) .icon-wrap {
                transform: translateY(-1px) scale(1.02);
                box-shadow:
                    var(--glass-inner-glow-subtle),
                    0 4px 12px -2px color-mix(in srgb, var(--text-primary) 16%, transparent);
            }
            :host([layout="menu"]) .icon-wrap,
            :host([layout="compact"]) .icon-wrap {
                width: 56px;
                height: 56px;
            }
            .icon-wrap img {
                width: 100%;
                height: 100%;
                object-fit: contain;
            }
            .health-dot {
                position: absolute;
                top: 4px;
                right: 4px;
                width: 10px;
                height: 10px;
                border-radius: 50%;
                background: var(--health-dot-color);
                box-shadow: 0 0 6px var(--health-dot-color);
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
                box-shadow: var(--glass-shadow-medium);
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
                transition:
                    transform var(--motion-duration-layout) var(--motion-ease-standard),
                    color var(--motion-duration-layout) var(--motion-ease-standard);
            }
            :host([layout="page"]) .hero-tile .icon-wrap {
                width: 72px;
                height: 72px;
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
                    height: 56px;
                }
            }
            @media (hover: hover) {
                a.hero-tile:not(:active):hover,
                button.hero-tile:not(:active):hover {
                    background: linear-gradient(
                        120deg,
                        color-mix(in srgb, var(--brand-from) 26%, transparent) 0%,
                        color-mix(in srgb, var(--brand-to) 16%, transparent) 55%,
                        color-mix(in srgb, var(--glass-solid-medium) 65%, transparent) 100%
                    );
                    border-color: color-mix(in srgb, var(--brand-from) 55%, var(--glass-border-medium));
                    box-shadow:
                        var(--glass-inner-glow-medium),
                        0 8px 24px -8px color-mix(in srgb, var(--brand-from) 42%, transparent),
                        0 20px 44px -16px color-mix(in srgb, var(--brand-to) 32%, transparent);
                }
                a.hero-tile:not(:active):hover .hero-arrow,
                button.hero-tile:not(:active):hover .hero-arrow {
                    transform: translateX(3px);
                    color: var(--text-primary);
                }
            }
            .tile--disabled {
                cursor: not-allowed;
                pointer-events: none;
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
        if (id === 'litserve' && this._activeCompanyId.value !== 'system') {
            return 'unhealthy';
        }
        return 'unknown';
    }

    _disabledForItem(id: string): boolean {
        const m = this.disabledById;
        if (m && typeof m === 'object' && typeof m[id] === 'boolean') {
            return m[id];
        }
        return id === 'litserve' && this._activeCompanyId.value !== 'system';
    }

    _navigate(serviceId: string): void {
        if (this.navigateMode === 'event-only') {
            this.emit('service-launch', { serviceId });
            return;
        }
        const url = buildServiceEntryUrl(serviceId);
        if (isStandalonePwaMode()) {
            window.location.href = url;
        } else {
            window.open(url, '_blank', 'noopener,noreferrer');
        }
    }

    _onTileClick(e: Event, serviceId: string): void {
        e.preventDefault();
        e.stopPropagation();
        if (this._disabledForItem(serviceId)) {
            return;
        }
        this._navigate(serviceId);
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
        const featured = svc.featured === true;
        const tileClass = featured ? 'tile hero-tile' : 'tile';
        const iconBlock = html`
            <div class="icon-wrap" style=${brandStyle}>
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
            `;
        if (disabled) {
            return html`
                <div class="${tileClass} tile--disabled" data-service-id=${id} style=${brandStyle} aria-label=${title}>
                    ${inner}
                </div>
            `;
        }
        if (this.navigateMode === 'event-only') {
            return html`
                <button
                    type="button"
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
                    if (isStandalonePwaMode()) {
                        e.preventDefault();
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
                ${featured.map((svc) => this._renderTile(svc))}
                ${regular.map((svc) => this._renderTile(svc))}
            </div>
        `;
    }
}

customElements.define('platform-services-launcher', PlatformServicesLauncher);
