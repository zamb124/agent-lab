/**
 * dashboard-service-card — пресентейшнл-карточка одного сервиса:
 * бренд-градиентный «холст», крупное лого, заголовок/описание,
 * инфо-кнопка (i) на продуктовую страницу.
 *
 * Hit-area ``<a>``/``.card`` статична и не несёт визуала: весь визуал и
 * transform — во внутреннем ``.card__surface``. Подвижная поверхность внутри
 * неподвижной hit-area — hover не может потеряться у кромки (осцилляция
 * «карточка уехала из-под курсора» невозможна физически).
 *
 * Никаких подписок на state и HTTP — только props.
 */

import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-icon.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';

export class DashboardServiceCard extends PlatformElement {
    static i18nNamespace = 'frontend';

    static override properties: PropertyDeclarations = {
        svcId: { type: String, attribute: 'svc-id' },
        nameKey: { type: String, attribute: 'name-key' },
        descriptionKey: { type: String, attribute: 'description-key' },
        logoSrc: { type: String, attribute: 'logo-src' },
        href: { type: String },
        brandFrom: { type: String, attribute: 'brand-from' },
        brandTo: { type: String, attribute: 'brand-to' },
        productKey: { type: String, attribute: 'product-key' },
        enterIndex: { type: Number, attribute: 'enter-index' },
        disabled: { type: Boolean },
    }
    declare svcId: string;
    declare nameKey: string;
    declare descriptionKey: string;
    declare logoSrc: string;
    declare href: string;
    declare brandFrom: string;
    declare brandTo: string;
    declare productKey: string;
    declare enterIndex: number;
    declare disabled: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                position: relative;
                min-width: 0;
                max-width: 100%;
            }
            .card {
                flex: 1 1 auto;
                min-height: 0;
                display: flex;
                flex-direction: column;
                max-width: 100%;
                box-sizing: border-box;
                color: inherit;
                text-decoration: none;
                border-radius: var(--radius-2xl);
                animation: platformMotionEnterUp var(--motion-duration-enter)
                    var(--motion-ease-decelerate) both;
                animation-delay: calc(var(--enter-index, 0) * 40ms);
            }
            .card:focus-visible {
                outline: 2px solid var(--accent);
                outline-offset: 3px;
            }
            .card__surface {
                box-sizing: border-box;
                position: relative;
                display: flex;
                flex-direction: column;
                gap: var(--space-4);
                flex: 1 1 auto;
                min-height: 176px;
                padding: var(--space-6);
                border-radius: var(--radius-2xl);
                background: var(--glass-solid-medium);
                backdrop-filter: blur(var(--glass-blur-medium));
                -webkit-backdrop-filter: blur(var(--glass-blur-medium));
                border: 1px solid var(--glass-border-medium);
                box-shadow: var(--glass-shadow-medium);
                overflow: hidden;
                isolation: isolate;
                transition: transform 300ms var(--motion-ease-decelerate),
                            box-shadow 300ms var(--motion-ease-decelerate),
                            border-color var(--motion-duration-layout) var(--motion-ease-standard);
            }
            .card__surface::before {
                content: '';
                position: absolute;
                inset: 0 0 auto 0;
                height: 4px;
                background: linear-gradient(90deg, var(--brand-from) 0%, var(--brand-to) 100%);
                pointer-events: none;
                transition: box-shadow 300ms var(--motion-ease-decelerate),
                            filter 300ms var(--motion-ease-decelerate);
            }
            .card__surface::after {
                content: '';
                position: absolute;
                inset: -40% -20% auto auto;
                width: 320px;
                height: 320px;
                background: radial-gradient(circle at 50% 50%, var(--brand-from), transparent 70%);
                opacity: 0.18;
                pointer-events: none;
                z-index: -1;
                transition: opacity 320ms var(--motion-ease-decelerate);
            }
            .card__surface > * { position: relative; z-index: 1; }
            .card__surface > .card__sheen {
                position: absolute;
                inset: 0;
                z-index: 2;
                pointer-events: none;
                background: linear-gradient(105deg,
                    transparent 38%,
                    color-mix(in srgb, var(--text-inverse, #fff) 7%, transparent) 50%,
                    transparent 62%);
                transform: translateX(-130%);
            }
            /* Hover — два отдельных правила: экзотический селектор в одном
               списке с базовым уронил бы всё правило в браузере без его поддержки. */
            @media (hover: hover) {
                .card:hover .card__surface {
                    transform: translateY(-5px);
                    box-shadow: var(--glass-shadow-strong),
                        0 20px 48px -16px color-mix(in srgb, var(--brand-from) 32%, transparent);
                    border-color: var(--glass-border-glow);
                }
                :host:has(.info:hover) .card__surface {
                    transform: translateY(-5px);
                    box-shadow: var(--glass-shadow-strong),
                        0 20px 48px -16px color-mix(in srgb, var(--brand-from) 32%, transparent);
                    border-color: var(--glass-border-glow);
                }
                .card:hover .card__surface::before,
                :host:has(.info:hover) .card__surface::before {
                    box-shadow: 0 0 14px 0 color-mix(in srgb, var(--brand-from) 65%, transparent);
                    filter: saturate(1.35);
                }
                .card:hover .card__surface::after,
                :host:has(.info:hover) .card__surface::after {
                    opacity: 0.38;
                }
                .card:hover .logo,
                :host:has(.info:hover) .logo {
                    transform: scale(1.06);
                }
                .card:hover .card__sheen {
                    transform: translateX(130%);
                    transition: transform 900ms var(--motion-ease-decelerate);
                }
            }
            .card:active .card__surface {
                transform: translateY(-2px) scale(0.99);
                transition-duration: var(--motion-duration-micro);
            }
            .card--disabled {
                cursor: not-allowed;
                pointer-events: none;
                opacity: 0.82;
            }
            .card--disabled .card__surface,
            .card--disabled:hover .card__surface {
                transform: none;
                box-shadow: var(--glass-shadow-medium);
            }
            .head { display: flex; align-items: center; gap: var(--space-4); }
            .logo {
                width: 56px;
                height: 56px;
                flex-shrink: 0;
                border-radius: var(--radius-lg);
                background: linear-gradient(135deg,
                    color-mix(in srgb, var(--brand-from) 22%, transparent) 0%,
                    color-mix(in srgb, var(--brand-to) 22%, transparent) 100%);
                border: 1px solid var(--glass-border-subtle);
                display: flex;
                align-items: center;
                justify-content: center;
                padding: var(--space-2);
                transition: transform 300ms var(--motion-ease-decelerate);
            }
            .logo img { width: 100%; height: 100%; }
            .title {
                font-size: var(--text-xl);
                font-weight: var(--font-semibold);
                color: var(--text-primary);
            }
            .description {
                color: var(--text-secondary);
                font-size: var(--text-sm);
                line-height: 1.5;
                flex: 1;
                min-height: 4.5em;
                display: -webkit-box;
                -webkit-line-clamp: 3;
                -webkit-box-orient: vertical;
                overflow: hidden;
            }
            .info {
                position: absolute;
                top: var(--space-3);
                right: var(--space-3);
                z-index: 2;
                width: 28px;
                height: 28px;
                padding: 0;
                display: flex;
                align-items: center;
                justify-content: center;
                border: none;
                border-radius: var(--radius-full);
                background: transparent;
                color: var(--text-tertiary);
                cursor: pointer;
                transition: var(--motion-transition-interactive);
            }
            .info:hover {
                background: var(--glass-tint-strong);
                color: var(--text-primary);
                transform: scale(1.1);
            }
            .info:active { transform: scale(0.92); }
            .info:focus-visible {
                outline: 2px solid var(--accent);
                outline-offset: 2px;
            }
            @media (prefers-reduced-motion: reduce) {
                .card {
                    animation: none;
                }
                .card__surface,
                .card__surface::before,
                .card__surface::after,
                .logo,
                .info {
                    transition: none;
                }
                .card:hover .card__surface,
                .card:active .card__surface {
                    transform: none;
                }
                .card:hover .card__sheen {
                    transform: translateX(-130%);
                    transition: none;
                }
                .card:hover .logo,
                :host:has(.info:hover) .logo {
                    transform: none;
                }
            }
        `,
    ];

    constructor() {
        super();
        this.svcId = '';
        this.nameKey = '';
        this.descriptionKey = '';
        this.logoSrc = '';
        this.href = '';
        this.brandFrom = 'var(--accent)';
        this.brandTo = 'var(--info)';
        this.productKey = '';
        this.enterIndex = 0;
        this.disabled = false;
    }

    _onInfoClick(e: Event) {
        e.preventDefault();
        e.stopPropagation();
        this.emit('info');
    }

    override render(): TemplateResult {
        const cardStyle = `--brand-from: ${this.brandFrom}; --brand-to: ${this.brandTo};`;
        const enterStyle = `--enter-index: ${this.enterIndex};`;
        const title = this.t(this.nameKey, null, 'platform');
        const description = this.t(this.descriptionKey, null, 'platform');
        const surface = html`
            <div class="card__surface" style=${cardStyle}>
                <div class="card__sheen"></div>
                <div class="head">
                    <div class="logo"><img src=${this.logoSrc} alt=${title}></div>
                    <div class="title">${title}</div>
                </div>
                <div class="description">${description}</div>
            </div>
        `;
        const infoLabel = this.t('console_home.service_info');
        const infoButton = this.productKey.length === 0
            ? nothing
            : html`
                <button
                    type="button"
                    class="info"
                    aria-label=${infoLabel}
                    title=${infoLabel}
                    @click=${this._onInfoClick}
                ><platform-icon name="info" size="16"></platform-icon></button>
            `;
        if (this.disabled) {
            return html`
            <div class="card card--disabled" aria-label=${title} style=${enterStyle}>
                ${surface}
            </div>`;
        }
        return html`
            <a class="card" href=${this.href} aria-label=${title} style=${enterStyle}>
                ${surface}
            </a>
            ${infoButton}
        `;
    }
}

customElements.define('dashboard-service-card', DashboardServiceCard);
