import { css, html } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { landingStoryStyles } from './landing-story.styles.js';

const FAQ_SLOT_COUNT = 10;

export class LandingFaq extends PlatformElement {
    static i18nNamespace = 'landing';
    static override styles = [PlatformElement.styles, landingStoryStyles, css`
        h2 { margin-bottom: var(--space-6); }
        details { border-bottom: 1px solid var(--marketing-cosmic-line-strong); }
        summary {
            cursor: pointer;
            font-size: clamp(1.05rem, 2vw, 1.35rem);
            padding-block: var(--space-4);
        }
        summary::marker { color: var(--marketing-cosmic-cyan); }
        p { max-width: 75ch; padding-bottom: var(--space-6); }
    `];

    override render() {
        return html`
            <h2>${this.t('faq.tag')}</h2>
            ${Array.from({ length: FAQ_SLOT_COUNT }, (_, i) => html`
                <details ?open=${i === 0}>
                    <summary>${this.t('faq.slot' + (i + 1) + '_q')}</summary>
                    <p>${this.t('faq.slot' + (i + 1) + '_a')}</p>
                </details>
            `)}
        `;
    }
}

customElements.define('landing-faq', LandingFaq);
