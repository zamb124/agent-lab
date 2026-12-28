/**
 * Страница лендинга — главная страница.
 *
 * Космический слой: <cosmic-scope> монтирует WebGL-сцену, рельсу и
 * CosmicScrollController; секции размечены data-cosmic-chapter/hue/label —
 * сцена и рельса читают их через контроллер. Auth-модалка живёт глобально в
 * platform-modal-stack — открывается через helper openModal из
 * landing-header, landing-hero, landing-plans.
 */
import { html, css } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import '@platform/lib/components/auth-modal.js';
import { isAllowedLandingScrollSectionId, takePendingLandingSectionTarget } from '../components/landing/landing-section-scroll.js';
import { CosmicScope } from '../components/cosmic/cosmic-scope.js';
import { cosmicPinStyles } from '@platform/lib/styles/shared/cosmic-marketing.styles.js';
import type { CSSResultGroup, PropertyValues, TemplateResult } from 'lit';

export class LandingPage extends PlatformPage {
    static i18nNamespace = 'landing';

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        cosmicPinStyles,
        css`
            :host {
                display: block;
                width: 100%;
                max-width: 100%;
                box-sizing: border-box;
                background: var(--marketing-cosmic-bg);
                color: var(--marketing-cosmic-text);
            }
            .landing-container {
                max-width: 100%;
                overflow-x: clip;
                box-sizing: border-box;
                --cosmic-scene-opacity: 0.26;
            }
            landing-header {
                --marketing-header-bg: color-mix(in srgb, var(--marketing-cosmic-bg) 92%, transparent);
            }
            section { position: relative; scroll-margin-top: 88px; }
            section:focus-visible { outline: 2px solid var(--accent); outline-offset: -3px; }
        `,
    ];

    override firstUpdated(changedProps: PropertyValues<this>): void {
        super.firstUpdated(changedProps);
        requestAnimationFrame(() => {
            requestAnimationFrame(() => this._consumePendingLandingScroll());
        });
    }

    _consumePendingLandingScroll() {
        const pending = takePendingLandingSectionTarget();
        const hash = window.location.hash.slice(1);
        const sectionId = pending ?? (isAllowedLandingScrollSectionId(hash) ? hash : null);
        if (sectionId === null) {
            return;
        }
        this._showSection(sectionId);
    }

    private _showSection(sectionId: string) {
        const root = this.shadowRoot;
        if (!root) {
            return;
        }
        const target = root.getElementById(sectionId);
        if (!target) {
            return;
        }
        if (target.hasAttribute('tabindex')) target.focus({ preventScroll: true });
        const scope = root.querySelector('cosmic-scope');
        if (scope instanceof CosmicScope) {
            scope.scrollToSection(target);
            return;
        }
        target.scrollIntoView({ block: 'start' });
    }

    override render(): TemplateResult {
        return html`
            <cosmic-scope class="landing-container">
                <landing-header></landing-header>
                <section id="hero" data-cosmic-chapter data-cosmic-hue="196" data-cosmic-label=${this.t('cosmic.label_hero')}><landing-hero @show-example=${() => this._showSection('example')}></landing-hero></section>
                <section id="example" tabindex="-1" data-cosmic-chapter data-cosmic-hue="266" data-cosmic-label=${this.t('cosmic.label_example')}><landing-example></landing-example></section>
                <section id="costs" tabindex="-1" data-cosmic-chapter data-cosmic-hue="190" data-cosmic-label=${this.t('cosmic.label_costs')}><landing-costs></landing-costs></section>
                <section id="about" data-cosmic-chapter data-cosmic-hue="235" data-cosmic-label=${this.t('cosmic.label_about')}><landing-about></landing-about></section>
                <section id="demo-agents" data-cosmic-chapter data-cosmic-hue="222" data-cosmic-label=${this.t('cosmic.label_agents')}><landing-home-demo-agents></landing-home-demo-agents></section>
                <section id="abilities" data-cosmic-chapter data-cosmic-pin="2" data-cosmic-hue="252" data-cosmic-label=${this.t('cosmic.label_abilities')}><landing-abilities></landing-abilities></section>
                <section id="plans" data-cosmic-chapter data-cosmic-hue="242" data-cosmic-label=${this.t('cosmic.label_plans')}><landing-plans></landing-plans></section>
                <section id="trust" data-cosmic-chapter data-cosmic-hue="208" data-cosmic-label=${this.t('cosmic.label_trust')}><landing-trust></landing-trust></section>
                <section id="faq" data-cosmic-chapter data-cosmic-hue="198" data-cosmic-label=${this.t('cosmic.label_faq')}><landing-faq></landing-faq></section>
                <section id="cta" data-cosmic-chapter data-cosmic-hue="186" data-cosmic-label=${this.t('cosmic.label_cta')}><landing-cta></landing-cta></section>
                <landing-footer></landing-footer>
            </cosmic-scope>
        `;
    }
}

customElements.define('landing-page', LandingPage);
