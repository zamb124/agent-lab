/**
 * SettingsHubPage — точка входа в настройки NETWORKLE:
 *
 *   - templates           — каталог шаблонов пространств.
 *   - namespace_imports   — задачи импорта знаний в пространства.
 *   - relationship_types  — типы связей.
 *
 * Сами разделы рендерятся отдельными страницами; здесь — карточный навигатор.
 */

import { html, css } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-icon.js';
import type {
    CSSResultGroup,
    TemplateResult,
} from 'lit';

const CARDS = [
    { route: 'namespaces',             icon: 'folder',   key: 'card_namespaces' },
    { route: 'templates',          icon: 'layers',   key: 'card_templates' },
    { route: 'namespace_imports',  icon: 'workflow', key: 'card_namespace_imports' },
    { route: 'relationship_types', icon: 'network',  key: 'card_relationship_types' },
];

export class NetworkleSettingsHubPage extends PlatformPage {
    static i18nNamespace = 'networkle';

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                width: 100%;
                height: 100%;
                min-height: 0;
                overflow: hidden;
            }

            .scroll {
                flex: 1;
                min-height: 0;
                /* При подъёме карточки рамка остаётся внутри области прокрутки. */
                margin-block-start: calc(-1 * var(--space-1));
                padding-block-start: var(--space-1);
                overflow-y: auto;
                overflow-x: hidden;
            }

            .grid {
                display: grid;
                grid-template-columns: repeat(auto-fill, minmax(min(100%, 280px), 1fr));
                gap: var(--space-4);
            }

            .card {
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
                padding: var(--space-5);
                background: var(--glass-solid-subtle);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-lg);
                cursor: pointer;
                transition: border-color var(--motion-duration-micro),
                            background var(--motion-duration-micro),
                            transform var(--motion-duration-micro),
                            box-shadow var(--motion-duration-micro);
                color: var(--text-primary);
                text-align: left;
                font: inherit;
            }

            .card:hover {
                border-color: var(--accent);
                background: var(--glass-solid-medium);
                transform: translateY(-2px);
                box-shadow: var(--glass-shadow-subtle);
            }

            .card:focus-visible {
                outline: 2px solid var(--accent);
                outline-offset: -2px;
            }

            .card-icon {
                width: 48px;
                height: 48px;
                border-radius: var(--radius-lg);
                background: var(--glass-solid-medium);
                border: 1px solid var(--glass-border-subtle);
                color: var(--text-secondary);
                display: flex;
                align-items: center;
                justify-content: center;
                transition: border-color var(--motion-duration-micro),
                            color var(--motion-duration-micro);
            }

            .card:hover .card-icon {
                border-color: var(--accent);
                color: var(--accent);
            }

            .card-title {
                font-size: var(--text-lg);
                font-weight: var(--font-semibold);
                margin: 0;
            }

            .card-description {
                color: var(--text-secondary);
                font-size: var(--text-sm);
                line-height: 1.5;
                margin: 0;
            }

            .card-arrow {
                color: var(--text-tertiary);
                align-self: flex-end;
                transition: transform var(--motion-duration-micro),
                            color var(--motion-duration-micro);
            }

            .card:hover .card-arrow {
                transform: translateX(4px);
                color: var(--text-primary);
            }

            @media (max-width: 767px) {
                .grid {
                    grid-template-columns: 1fr;
                    gap: var(--page-card-gap);
                }
                .card {
                    display: grid;
                    grid-template-columns: auto 1fr auto;
                    column-gap: var(--space-3);
                    row-gap: var(--space-1);
                    padding: var(--space-3);
                    align-items: center;
                }
                .card-icon {
                    grid-row: 1 / 3;
                    width: var(--control-height-compact);
                    height: var(--control-height-compact);
                    border-radius: var(--radius-md);
                }
                .card-title { font-size: var(--text-base); }
                .card-description { grid-column: 2; line-height: 1.35; }
                .card-arrow { grid-area: 1 / 3 / 3; align-self: center; }
            }
        `,
    ];

    override render(): TemplateResult {
        return html`
            <page-header
                title=${this.t('settings_hub_page.title')}
            ></page-header>
            <div class="scroll">
                <div class="grid">
                    ${CARDS.map((card) => html`
                        <button class="card" @click=${() => this.navigate(card.route)}>
                            <div class="card-icon">
                                <platform-icon name=${card.icon} size="24"></platform-icon>
                            </div>
                            <h3 class="card-title">${this.t(`settings_hub_page.${card.key}_title`)}</h3>
                            <p class="card-description">${this.t(`settings_hub_page.${card.key}_description`)}</p>
                            <div class="card-arrow">
                                <platform-icon name="arrow-right" size="16"></platform-icon>
                            </div>
                        </button>
                    `)}
                </div>
            </div>
        `;
    }
}

customElements.define('networkle-settings-hub-page', NetworkleSettingsHubPage);
