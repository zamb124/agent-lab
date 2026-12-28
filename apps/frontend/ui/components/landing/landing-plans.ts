import { css, html } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-button.js';
import { FrontendLeadFormModal } from '../../modals/lead-form-modal.js';
import { trackPublicGoal } from '../../_helpers/public-analytics.js';
import { landingStoryStyles } from './landing-story.styles.js';

export class LandingPlans extends PlatformElement {
    static i18nNamespace = 'landing';
    static override styles = [PlatformElement.styles, landingStoryStyles, css`
        .columns .plan {
            background: var(--marketing-cosmic-panel-bg);
            border: 1px solid var(--marketing-cosmic-panel-border);
            border-radius: var(--radius-xl);
            padding: clamp(20px, 2vw, 32px);
        }
        .columns .self { border-color: var(--marketing-cosmic-cyan); }
        .price { color: var(--marketing-cosmic-cyan); font-size: 1.15rem; }
        ul { margin: 0 0 var(--space-3); padding-inline-start: var(--space-4); }
        li + li { margin-top: var(--space-2); }
        li::marker { color: var(--marketing-cosmic-cyan); }
        platform-button { margin-top: auto; align-self: flex-start; max-width: 100%; }
        @media (max-width: 1020px) { .columns { grid-template-columns: 1fr; } }
    `];

    private _choose(plan: 'self' | 'business' | 'enterprise') {
        if (plan === 'self') {
            trackPublicGoal('landing_start');
            this.openModal('auth.login');
        } else {
            this.openModal(FrontendLeadFormModal, { initialComment: this.t('plans.' + plan + '_request') });
        }
    }

    override render() {
        const plans = ['self', 'business', 'enterprise'] as const;
        return html`
            <h2>${this.t('plans.title')}</h2>
            <div class="columns">
                ${plans.map(plan => html`
                    <article class="plan ${plan}">
                        <h3>${this.t('plans.' + plan + '_name')}</h3>
                        <strong class="price">${this.t('plans.' + plan + '_price')}</strong>
                        <p>${this.t('plans.' + plan + '_description')}</p>
                        <ul>${[1, 2, 3].map(i => html`<li>${this.t('plans.' + plan + '_li' + i)}</li>`)}</ul>
                        <platform-button variant=${plan === 'self' ? 'primary' : 'secondary'} @click=${() => this._choose(plan)}>
                            ${this.t('plans.' + plan + '_cta')}
                        </platform-button>
                    </article>
                `)}
            </div>
        `;
    }
}

customElements.define('landing-plans', LandingPlans);
