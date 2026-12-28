import { css, html } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { landingStoryStyles } from './landing-story.styles.js';

export class LandingAbout extends PlatformElement {
    static i18nNamespace = 'landing';
    static override styles = [PlatformElement.styles, landingStoryStyles, css`
        .columns article { padding-top: var(--space-6); }
        .more { display: flex; flex-wrap: wrap; gap: var(--space-3) var(--space-6); }
        .more a { color: var(--marketing-cosmic-text); padding-block: 10px; }
    `];

    override render() {
        const prefix = this.platformLocale === 'en' ? '/en' : '';
        const tasks = [['reply', 'agents'], ['orders', 'shop'], ['terms', 'memory']] as const;
        return html`
            <p class="kicker">${this.t('about.kicker')}</p>
            <h2>${this.t('about.title')}</h2>
            <div class="columns">
                ${tasks.map(([task, path]) => html`<article>
                    <h3>${this.t('about.' + task)}</h3>
                    <p>${this.t('about.' + task + '_text')}</p>
                    <a href=${prefix + '/products/' + path}>${this.t('about.' + task + '_link')}</a>
                </article>`)}
            </div>
            <div class="more">
                ${['worktracker', 'wiki', 'networkle', 'sync', 'documents', 'geo', 'stock'].map(path => html`
                    <a href=${prefix + '/products/' + path}>${this.t('about.' + path)}</a>
                `)}
            </div>
        `;
    }
}

customElements.define('landing-about', LandingAbout);
