/**
 * Секция главной: три публичных демо-агента (lawyer, support_demo, psy) + flow-ui-drawer.
 */
import { responsiveColumns } from '@platform/lib/styles/shared/grid.styles.js';
import { html, css } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { resolveDocumentationHref } from '@platform/lib/utils/documentation-url.js';
import { trackPublicGoal } from '../../_helpers/public-analytics.js';
import { LandingDemo } from './landing-demo.js';
import '@platform/lib/components/glass-card.js';
import '@platform/lib/components/glass-button.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/platform-empty-state.js';
import type {CSSResultGroup, TemplateResult} from 'lit';

const HOME_DEMO_FLOW_ORDER = Object.freeze(['support_demo', 'lawyer', 'psy']);

export class LandingHomeDemoAgents extends PlatformElement {
    static i18nNamespace = 'landing';

    private readonly demo = new LandingDemo(this);

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                width: 100%;
                box-sizing: border-box;
            }
            .wrap {
                max-width: 1200px;
                margin: 0 auto;
                padding: var(--space-8) 20px;
                box-sizing: border-box;
            }
            .head {
                text-align: center;
                margin-bottom: var(--space-8);
            }
            h2 {
                font-family: var(--font-sans); letter-spacing: var(--tracking-tight);
                font-size: clamp(1.5rem, 4vw, 2.25rem);
                font-weight: 600;
                margin: 0 0 var(--space-3);
                line-height: 1.2;
            }
            .lede {
                font-family: var(--font-sans);
                font-size: var(--text-sm);
                line-height: 1.6;
                color: var(--text-secondary);
                max-width: 40rem;
                margin: 0 auto;
            }
            .toolbar {
                display: flex;
                justify-content: center;
                margin-top: var(--space-4);
            }
            .grid {
                display: grid;
                ${responsiveColumns('auto-fill', 280)}
                gap: var(--space-6);
            }
            .card-image {
                width: 100%;
                aspect-ratio: 16 / 10;
                object-fit: cover;
                border-radius: var(--radius-md);
                display: block;
                background: var(--glass-bg-subtle);
            }
            .card-body {
                padding: var(--space-4) 0 0;
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
                flex: 1;
            }
            .card-title {
                font-size: var(--text-lg);
                font-weight: 600;
                margin: 0;
            }
            .card-desc {
                font-size: var(--text-sm);
                color: var(--text-secondary);
                margin: 0;
                line-height: 1.5;
                flex: 1;
            }
            .card-actions {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-2);
                margin-top: var(--space-2);
            }
            .state-center {
                display: flex;
                flex-direction: column;
                align-items: center;
                justify-content: center;
                gap: var(--space-4);
                min-height: 160px;
                font-family: var(--font-sans);
                color: var(--text-secondary);
            }
            .guide { color: var(--marketing-cosmic-cyan); }
            .err {
                color: var(--error);
                text-align: center;
                max-width: 36rem;
            }
        `,
    ];

    private readonly _visibility = new IntersectionObserver(entries => {
        if (entries.some(entry => entry.isIntersecting)) {
            trackPublicGoal('demo_view');
            this._visibility.disconnect();
        }
    });

    override disconnectedCallback(): void {
        this._visibility.disconnect();
        super.disconnectedCallback();
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this._visibility.observe(this);
        void this.demo.catalog.run(null);
    }

    _hire() {
        this.openModal('auth.login');
    }

    override render(): TemplateResult {
        const busy = this.demo.catalog.busy;
        const err = this.demo.catalog.error;
        const allItems = this.demo.items;
        const items = HOME_DEMO_FLOW_ORDER.flatMap(id => allItems.filter(item => item.flow_id === id).slice(0, 1));

        return html`
            <div class="wrap">
                <header class="head">
                    <h2>${this.t('home_demo_agents.title')}</h2>
                    <p class="lede">${this.t('home_demo_agents.subtitle')}</p>
                    ${!busy && !items.some(card => card.flow_id === 'support_demo') ? html`
                        <a class="guide" href=${resolveDocumentationHref('/documentation/scenarios/flows/create-first-agent/', { locale: this.platformLocale })}>
                            ${this.t('home_demo_agents.guide')}
                        </a>` : ''}
                    <div class="toolbar">
                        <glass-button variant="secondary" size="sm" @click=${() => this.navigate('digital-workers')}>
                            ${this.t('home_demo_agents.view_all')}
                        </glass-button>
                    </div>
                </header>

                ${busy && allItems.length === 0
                    ? html`<platform-empty-state loading></platform-empty-state>`
                    : ''}
                ${err !== null && allItems.length === 0
                    ? html`<platform-empty-state icon="error" title=${this.t('digital_workers.load_error')}></platform-empty-state>`
                    : ''}
                ${!busy && err === null && allItems.length === 0
                    ? html`<platform-empty-state icon="agent" title=${this.t('digital_workers.empty')}></platform-empty-state>`
                    : ''}
                ${!busy && err === null && allItems.length > 0 && items.length === 0
                    ? html`<platform-empty-state icon="search" title=${this.t('home_demo_agents.filter_empty')}></platform-empty-state>`
                    : ''}

                ${items.length > 0
                    ? html`
                          <div class="grid">
                              ${items.map((card) => html`
                                      <glass-card>
                                          <img
                                              class="card-image"
                                              src=${card.landing_card_image_url}
                                              alt=""
                                              loading="lazy"
                                          />
                                          <div class="card-body">
                                              <h3 class="card-title">${card.name}</h3>
                                              <p class="card-desc">
                                                  ${typeof card.greeting_message === 'string' && card.greeting_message !== ''
                                                      ? card.greeting_message
                                                      : this.t('digital_workers.card_fallback_desc')}
                                              </p>
                                              <div class="card-actions">
                                                  <glass-button
                                                      variant="primary"
                                                      size="sm"
                                                      @click=${() => this.demo.open(card)}
                                                  >
                                                      ${this.t('digital_workers.cta_try')}
                                                  </glass-button>
                                                  <glass-button variant="secondary" size="sm" @click=${this._hire}>
                                                      ${this.t('digital_workers.cta_hire')}
                                                  </glass-button>
                                              </div>
                                          </div>
                                      </glass-card>
                                  `,
                              )}
                          </div>
                      `
                    : ''}
            </div>
            ${this.demo.render()}
        `;
    }
}

customElements.define('landing-home-demo-agents', LandingHomeDemoAgents);
