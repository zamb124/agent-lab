import { css, html } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-button.js';
import { FrontendLeadFormModal } from '../../modals/lead-form-modal.js';
import { trackPublicGoal } from '../../_helpers/public-analytics.js';
import { landingStoryStyles } from './landing-story.styles.js';

export class LandingCta extends PlatformElement {
    static i18nNamespace = 'landing';
    static override styles = [PlatformElement.styles, landingStoryStyles, css`
        :host { text-align: center; }
        h2, p { margin-inline: auto; }
        p { margin-block: var(--space-5); }
        .actions { display: flex; flex-wrap: wrap; justify-content: center; gap: var(--space-3); }
    `];

    private _start() {
        trackPublicGoal('landing_start');
        this.openModal('auth.login');
    }

    override render() {
        return html`
            <h2>${this.t('cta.title_plain')}</h2>
            <p class="note">${this.t('hero.terms')}</p>
            <div class="actions">
                <platform-button variant="primary" @click=${this._start}>${this.t('hero.start_button')}</platform-button>
                <platform-button variant="secondary" @click=${() => this.openModal(FrontendLeadFormModal)}>${this.t('cta.button')}</platform-button>
            </div>
        `;
    }
}

customElements.define('landing-cta', LandingCta);
