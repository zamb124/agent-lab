/**
 * Публичный каталог демо-агентов: карточки + пробный чат через <flow-ui-drawer>.
 */
import { html, css } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import { marketingPublicContentPageStyles } from '@platform/lib/styles/shared/marketing-section.styles.js';
import { LandingDemo } from '../components/landing/landing-demo.js';
import '@platform/lib/components/platform-breadcrumbs.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/platform-empty-state.js';
import '../components/landing/landing-header.js';
import '../components/landing/landing-footer.js';
import '../components/cosmic/cosmic-scope.js';
import '../components/cosmic/scramble-text.js';
import type {CSSResultGroup, TemplateResult} from 'lit';

export class LandingDigitalWorkersPage extends PlatformPage {
    static i18nNamespace = 'landing';

    private readonly demo = new LandingDemo(this);

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        ...marketingPublicContentPageStyles,
        css`
            .marketing-digital-workers {
                max-width: var(--marketing-content-max-width);
            }

            platform-breadcrumbs {
                display: block;
                margin-bottom: var(--space-6);
            }

            .marketing-digital-workers-disclaimer {
                max-width: 48rem;
                margin: 0 auto var(--space-10);
                padding: var(--space-4);
                border-radius: var(--radius-md);
                border: 1px solid var(--glass-border-medium);
                background: var(--glass-bg-subtle);
                font-size: var(--text-sm);
                line-height: var(--leading-relaxed);
                color: var(--text-tertiary);
                text-align: center;
            }

            .marketing-digital-workers-grid {
                display: grid;
                grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
                gap: var(--space-6);
            }

            .marketing-digital-workers-card {
                overflow: hidden;
                padding: 0;
                display: flex;
                flex-direction: column;
            }

            .marketing-digital-workers-card-image {
                width: 100%;
                aspect-ratio: 16 / 10;
                object-fit: cover;
            }

            .marketing-digital-workers-card-body {
                padding: var(--space-6);
                display: flex;
                flex-direction: column;
                gap: var(--space-4);
                flex: 1;
            }

            .marketing-digital-workers-card-title {
                font-size: var(--text-lg);
                font-weight: var(--font-semibold);
                margin: 0;
                color: var(--text-primary);
            }

            .marketing-digital-workers-card-desc {
                font-size: var(--text-base);
                line-height: var(--leading-relaxed);
                color: var(--text-secondary);
                margin: 0;
                flex: 1;
            }

            .marketing-digital-workers-card-actions {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-3);
            }

            .marketing-digital-workers-state {
                display: grid;
                place-items: center;
                min-height: 12rem;
                color: var(--text-secondary);
            }

            .marketing-digital-workers-state.is-error {
                color: var(--error);
            }
        `,
    ];

    override connectedCallback(): void {
        super.connectedCallback();
        void this.demo.catalog.run(null);
    }

    _hire() {
        this.openModal('auth.login');
    }

    override render(): TemplateResult {
        const busy = this.demo.catalog.busy;
        const err = this.demo.catalog.error;
        const items = this.demo.items;

        return html`
            <cosmic-scope reading class="marketing-page-container">
                <landing-header></landing-header>
                <section data-cosmic-chapter data-cosmic-hue="252" data-cosmic-label=${this.t('digital_workers.title')}>
                <div class="marketing-content marketing-digital-workers">
                    <platform-breadcrumbs></platform-breadcrumbs>
                    <header class="marketing-content-hero">
                        <h1 class="marketing-content-title"><scramble-text .text=${this.t('digital_workers.title')}></scramble-text></h1>
                        <p class="marketing-content-lede">${this.t('digital_workers.subtitle')}</p>
                    </header>
                    <p class="marketing-digital-workers-disclaimer">${this.t('digital_workers.disclaimer')}</p>

                    ${busy && items.length === 0
                        ? html`<platform-empty-state loading></platform-empty-state>`
                        : ''}
                    ${err !== null && items.length === 0
                        ? html`<div class="marketing-digital-workers-state is-error">${this.t('digital_workers.load_error')}</div>`
                        : ''}
                    ${!busy && err === null && items.length === 0
                        ? html`<div class="marketing-digital-workers-state">${this.t('digital_workers.empty')}</div>`
                        : ''}

                    ${items.length > 0
                        ? html`
                              <div class="marketing-digital-workers-grid">
                                  ${items.map((card) => html`
                                          <article class="marketing-content-card glass-medium marketing-digital-workers-card">
                                              <img
                                                  class="marketing-digital-workers-card-image"
                                                  src=${card.landing_card_image_url}
                                                  alt=""
                                                  loading="lazy"
                                              />
                                              <div class="marketing-digital-workers-card-body">
                                                  <h2 class="marketing-digital-workers-card-title">${card.name}</h2>
                                                  <p class="marketing-digital-workers-card-desc">
                                                      ${typeof card.greeting_message === 'string' &&
                                                      card.greeting_message !== ''
                                                          ? card.greeting_message
                                                          : this.t('digital_workers.card_fallback_desc')}
                                                  </p>
                                                  <div class="marketing-digital-workers-card-actions">
                                                      <platform-button
                                                          variant="primary"
                                                          density="compact"
                                                          @click=${() => this.demo.open(card)}
                                                      >
                                                          ${this.t('digital_workers.cta_try')}
                                                      </platform-button>
                                                      <platform-button
                                                          variant="secondary"
                                                          density="compact"
                                                          @click=${this._hire}
                                                      >
                                                          ${this.t('digital_workers.cta_hire')}
                                                      </platform-button>
                                                  </div>
                                              </div>
                                          </article>
                                      `,
                                  )}
                              </div>
                          `
                        : ''}
                </div>
                </section>
                <landing-footer></landing-footer>
            </cosmic-scope>
            ${this.demo.render()}
        `;
    }
}

customElements.define('landing-digital-workers-page', LandingDigitalWorkersPage);
