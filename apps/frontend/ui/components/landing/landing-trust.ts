import { html } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { landingStoryStyles } from './landing-story.styles.js';

export class LandingTrust extends PlatformElement {
    static i18nNamespace = 'landing';
    static override styles = [PlatformElement.styles, landingStoryStyles];

    override render() {
        return html`
            <h2>${this.t('trust.title')}</h2>
            <div class="columns">
                ${['pd152', 'deploy', 'billing'].map(topic => html`
                    <article>
                        <h3>${this.t('trust.card_' + topic + '_title')}</h3>
                        <p>${this.t('trust.card_' + topic + '_text')}</p>
                    </article>
                `)}
            </div>
        `;
    }
}

customElements.define('landing-trust', LandingTrust);
