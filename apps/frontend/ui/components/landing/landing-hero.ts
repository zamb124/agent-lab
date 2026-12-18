import { publicSearchUrl, type PublicSearchMode } from '../../_helpers/public-search-route.js';
import { publicSearchStyles, renderPublicSearchForm } from '../public-search-form.js';
/**
 * Hero лендинга — главная секция лендинга
 */
import { html, css, nothing } from 'lit';
import { unsafeHTML } from 'lit/directives/unsafe-html.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import {
    setPendingPublicSearchFiles,
} from '../../_helpers/public-search-files.js';
import { markPublicSearchLandingTransition } from '../../_helpers/public-search-transition.js';
import { bindInputVisibleInVisualViewport } from '@platform/lib/utils/ensure-input-visible-in-visual-viewport.js';
import { getPlatformBrandBootstrap } from '@platform/lib/utils/platform-brand.js';
import { cosmicTypeStyles } from '@platform/lib/styles/shared/cosmic-marketing.styles.js';
import '@platform/lib/components/platform-icon.js';
import '../cosmic/scramble-text.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';

export class LandingHero extends PlatformElement {
    static i18nNamespace = 'landing';

    static override properties: PropertyDeclarations = {
        _searchQuery: { state: true },
        _searchMode: { state: true },
        _selectedFiles: { state: true },
    }
    declare _searchQuery: string;
    declare _searchMode: PublicSearchMode;
    declare _selectedFiles: File[];

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        cosmicTypeStyles,
        publicSearchStyles,
        css`
            :host {
                display: block;
                width: 100%;
                max-width: 100%;
                box-sizing: border-box;
                min-height: var(--app-vh, 100vh);
                position: relative;
                overflow: hidden;
            }

            .hero-container {
                max-width: 1440px;
                width: 100%;
                margin: 0 auto;
                box-sizing: border-box;
                display: grid;
                grid-template-columns: 1fr minmax(0, min(60vw, 760px)) 1fr;
                grid-template-areas: "title title title" "left search right" ". actions .";
                align-content: center;
                align-items: center;
                gap: clamp(var(--space-3), 3vh, var(--space-6));
                min-height: calc(var(--app-vh, 100vh) - 90px);
                padding: var(--space-4) var(--island-page-inset)
                    calc(var(--space-4) + var(--landing-consent-space, 0px));
                position: relative;
            }

            .hero-title {
                grid-area: title;
                font-family: var(--font-display);
                letter-spacing: 0.02em;
                font-weight: 500;
                font-size: min(16vw, clamp(6rem, 50dvh - 15rem, 23dvh), 15rem);
                line-height: 1;
                text-align: center;
                color: var(--marketing-cosmic-text);
                margin: 0;
                text-transform: uppercase;
                z-index: 12;
                white-space: nowrap;
                pointer-events: none;
                text-shadow: 0 0 60px color-mix(in srgb, var(--marketing-cosmic-cyan) 25%, transparent);
            }

            .search-shell {
                grid-area: search;
                position: relative;
                z-index: 24;
                width: 100%;
                border-radius: var(--radius-xl);
                padding: 10px;
                box-sizing: border-box;
                background: var(--marketing-cosmic-panel-bg);
                border: 1px solid var(--marketing-cosmic-panel-border);
                box-shadow: var(--marketing-cosmic-panel-shadow);
                backdrop-filter: blur(28px);
            }

            .hero-scroll-hint {
                position: absolute;
                left: var(--space-6);
                bottom: var(--space-6);
                z-index: 20;
                display: flex;
                align-items: center;
                gap: var(--space-2);
                font-family: var(--font-mono);
                font-size: 11px;
                letter-spacing: 0.12em;
                text-transform: uppercase;
                color: var(--marketing-cosmic-label);
            }

            .hero-scroll-hint::after {
                content: '';
                display: block;
                width: 42px;
                height: 1px;
                background: var(--marketing-cosmic-line-strong);
            }

            .search-line {
                min-height: 58px;
                display: grid;
                grid-template-columns: 44px minmax(0, 1fr) 44px;
                align-items: center;
                gap: 4px;
            }

            .search-icon {
                display: grid;
                place-items: center;
                color: var(--marketing-cosmic-label);
            }

            input[type='search'] {
                color: var(--marketing-cosmic-text);
            }

            input[type='search']::placeholder {
                color: var(--marketing-cosmic-label);
            }

            .send-button,
            .icon-tool {
                width: 44px;
                height: 44px;
                border: 0;
                display: grid;
                place-items: center;
                color: var(--marketing-cosmic-bg);
                background: var(--marketing-cosmic-cyan);
                clip-path: var(--marketing-cosmic-btn-clip);
                cursor: pointer;
                transition: transform 180ms ease, background 180ms ease, opacity 180ms ease;
            }

            .send-button:hover {
                background: var(--marketing-cosmic-text);
                transform: translateY(-1px);
            }

            .icon-tool:hover {
                border-color: var(--marketing-cosmic-cyan);
                color: var(--marketing-cosmic-text);
                transform: translateY(-1px);
            }

            .send-button:disabled,
            .icon-tool:disabled {
                cursor: default;
                opacity: 0.48;
                transform: none;
            }

            .tool-row {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: 10px;
                padding-top: 4px;
            }

            .mode-group,
            .side-tools {
                display: flex;
                align-items: center;
                gap: 8px;
                min-width: 0;
            }

            .mode-chip {
                height: 36px;
                border: 1px solid var(--marketing-cosmic-panel-border);
                border-radius: var(--radius-full);
                display: inline-flex;
                align-items: center;
                gap: 8px;
                padding: 0 13px;
                color: var(--marketing-cosmic-muted);
                background: transparent;
                font-family: var(--font-mono);
                font-weight: 500;
                font-size: 12px;
                letter-spacing: 0.04em;
                text-transform: uppercase;
                line-height: 1;
                white-space: nowrap;
                cursor: pointer;
                transition: transform 180ms ease, color 180ms ease, border-color 180ms ease;
            }

            .mode-chip:hover {
                color: var(--marketing-cosmic-text);
                border-color: var(--marketing-cosmic-panel-border-strong);
                transform: translateY(-1px);
            }

            .mode-chip[aria-pressed='true'] {
                color: var(--marketing-cosmic-cyan);
                border-color: var(--marketing-cosmic-cyan);
                background: var(--marketing-cosmic-glass);
            }

            .icon-tool {
                width: 36px;
                height: 36px;
                background: var(--marketing-cosmic-glass);
                border: 1px solid var(--marketing-cosmic-panel-border);
                color: var(--marketing-cosmic-muted);
            }

            .file-list {
                display: flex;
                flex: 1 1 auto;
                flex-wrap: nowrap;
                gap: 8px;
                min-width: 0;
                overflow-x: auto;
                padding: 0;
            }

            .file-chip {
                min-width: 0;
                max-width: 100%;
                height: 34px;
                display: inline-flex;
                align-items: center;
                gap: 8px;
                padding: 0 7px 0 10px;
                border-radius: var(--radius-full);
                color: var(--marketing-cosmic-muted);
                background: var(--marketing-cosmic-glass);
                border: 1px solid var(--marketing-cosmic-panel-border);
                box-sizing: border-box;
            }

            .file-label {
                min-width: 0;
                display: inline-flex;
                align-items: baseline;
                gap: 6px;
            }

            .file-name {
                min-width: 0;
                max-width: 210px;
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
                font: 500 13px/1 var(--font-sans);
            }

            .file-size {
                flex-shrink: 0;
                color: var(--marketing-cosmic-label);
                font-size: 12px;
                line-height: 1;
            }

            .file-remove {
                width: 24px;
                height: 24px;
                border: 0;
                border-radius: 50%;
                display: grid;
                place-items: center;
                color: var(--marketing-cosmic-muted);
                background: transparent;
                cursor: pointer;
                transition: color 160ms ease, background 160ms ease;
            }

            .file-remove:hover {
                color: var(--marketing-cosmic-text);
                background: var(--marketing-cosmic-glass-strong);
            }

            .hero-text-left, .hero-text-right {
                margin: 0;
                font-family: var(--font-mono);
                font-size: clamp(var(--text-sm), 1.25vw, var(--text-xl));
                line-height: 1.5;
                letter-spacing: 0.04em;
                text-transform: uppercase;
                color: var(--marketing-cosmic-label);
                text-wrap: balance;
                overflow-wrap: anywhere;
                z-index: 3;
            }

            .hero-text-left { grid-area: left; }
            .hero-text-right { grid-area: right; text-align: right; }

            .hero-cta-row {
                grid-area: actions;
                display: flex;
                flex-wrap: wrap;
                align-items: center;
                justify-content: center;
                gap: 12px;
                z-index: 11;
            }

            .hero-cta {
                padding: 14px 28px;
                border: 1px solid var(--marketing-cosmic-cyan);
                border-radius: 0;
                clip-path: var(--marketing-cosmic-btn-clip);
                font-family: var(--font-sans);
                font-weight: 600;
                font-size: 17px;
                line-height: 24px;
                cursor: pointer;
                transition: var(--motion-transition-interactive);
                white-space: nowrap;
                box-shadow: 0 0 32px color-mix(in srgb, var(--marketing-cosmic-cyan) 22%, transparent);
                text-align: center;
                text-decoration: none;
                background: var(--marketing-cosmic-cyan);
                color: var(--marketing-cosmic-bg);
            }

            .hero-cta:hover {
                background: var(--marketing-cosmic-text);
                border-color: var(--marketing-cosmic-text);
                transform: translateY(-2px);
            }

            .hero-cta-secondary {
                background: var(--marketing-cosmic-panel-bg);
                color: var(--marketing-cosmic-cyan);
                display: inline-flex;
                align-items: center;
                justify-content: center;
            }

            .hero-cta-secondary:hover {
                background: color-mix(in srgb, var(--marketing-cosmic-cyan) 14%, var(--marketing-cosmic-bg));
                border-color: var(--marketing-cosmic-cyan);
                color: var(--marketing-cosmic-text);
            }

            @media (max-width: 1199px) {
                .hero-container {
                    grid-template-columns: repeat(2, minmax(0, 1fr));
                    grid-template-areas: "title title" "search search" "actions actions" "left right";
                    max-width: 808px;
                }
                .hero-scroll-hint { display: none; }
            }

            @media (max-width: 768px) {
                .hero-container {
                    display: flex;
                    flex-direction: column;
                    gap: var(--space-3);
                    justify-content: center;
                }

                .hero-title {
                    font-size: min(80px, calc((100vw - 32px) / 5.2));
                    line-height: 1.05;
                }

                .search-shell {
                    border-radius: var(--radius-xl);
                    padding: var(--space-2);
                }

                .search-line {
                    grid-template-columns: 38px minmax(0, 1fr) 42px;
                    min-height: 50px;
                }

                input[type='search'] {
                    height: 48px;
                    font-size: 17px;
                }

                .hero-text-left,
                .hero-text-right {
                    order: 1;
                    text-align: center;
                    color: var(--marketing-cosmic-text);
                    font-size: var(--text-ui);
                    text-shadow: 0 1px 4px var(--marketing-cosmic-bg);
                }

                .hero-cta-row {
                    flex-direction: column;
                    width: 100%;
                }

                .hero-cta {
                    display: block;
                    width: 100%;
                    white-space: normal;
                    box-sizing: border-box;
                    padding: 12px 16px;
                }

                .hero-cta:hover {
                    transform: translateY(-2px);
                }

                :host-context(html[data-keyboard-visual='1']) .hero-text-left,
                :host-context(html[data-keyboard-visual='1']) .hero-text-right,
                :host-context(html[data-keyboard-visual='1']) .hero-cta-row {
                    display: none;
                }

                :host-context(html[data-keyboard-visual='1']) .hero-title {
                    font-size: min(48px, calc((100vw - 24px) / 5.2));
                    margin-bottom: 4px;
                }

                :host-context(html[data-keyboard-visual='1']) .search-shell {
                    position: sticky;
                    top: calc(var(--vv-offset-top, 0px) + 72px);
                    z-index: 20;
                    margin-top: 8px;
                }

                :host-context(html[data-keyboard-visual='1']) .hero-container {
                    padding-bottom: 12px;
                }
            }

            @media (max-width: 767px) and (max-height: 740px) {
                .hero-container {
                    padding-top: var(--space-2);
                    gap: var(--space-2);
                }
                .hero-title { font-size: min(14vw, 3rem); }
                .hero-cta-row {
                    display: grid;
                    grid-template-columns: repeat(2, minmax(0, 1fr));
                    gap: var(--space-2);
                    align-items: stretch;
                }
                .hero-cta {
                    display: grid;
                    place-items: center;
                    padding: var(--space-2);
                    font-size: var(--text-sm);
                    line-height: 1.3;
                    min-height: 44px;
                }
            }
        `
    ];

    constructor() {
        super();
        this._searchQuery = '';
        this._searchMode = 'quick';
        this._selectedFiles = [];
        /** @type {(() => void) | null} */
        this._releaseSearchInputViewport = null;
    }
    private _releaseSearchInputViewport: (() => void) | null = null;

    override firstUpdated(changedProperties: PropertyValues<this>): void {
        super.firstUpdated(changedProperties);
        this._bindSearchInputViewport();
    }

    override disconnectedCallback(): void {
        if (this._releaseSearchInputViewport !== null) {
            this._releaseSearchInputViewport();
            this._releaseSearchInputViewport = null;
        }
        super.disconnectedCallback();
    }

    _bindSearchInputViewport() {
        const root = this.renderRoot;
        if (!root) {
            return;
        }
        const input = root.querySelector('[data-role="public-search-input"]');
        if (!(input instanceof HTMLInputElement)) {
            return;
        }
        if (this._releaseSearchInputViewport !== null) {
            this._releaseSearchInputViewport();
        }
        this._releaseSearchInputViewport = bindInputVisibleInVisualViewport(input);
    }

    _handleCTA = () => {
        this.openModal('auth.login');
    };

    _submitSearch(event: Event) {
        event.preventDefault();
        const query = this._searchQuery.trim();
        if (query === '') {
            if (this._selectedFiles.length > 0) {
                this.toast('search_page.file_query_required', { type: 'warning' });
            }
            return;
        }
        const mode = this._searchMode;
        if (this._selectedFiles.length > 0) {
            setPendingPublicSearchFiles(this._selectedFiles);
        }
        markPublicSearchLandingTransition(query, mode);
        this.navigate('search', {}, {
            search: publicSearchUrl({ query, mode }),
        });
    }

    _renderSearch() {
        return renderPublicSearchForm({
            query: this._searchQuery,
            mode: this._searchMode,
            placeholder: this.t('hero.search_placeholder'),
            files: this._selectedFiles,
            t: (key) => this.t(key),
            onInput: (value) => { this._searchQuery = value; },
            onMode: (mode) => { this._searchMode = mode; },
            onFiles: (files) => { this._selectedFiles = files; },
            onFileError: (message) => this.toast('search_page.file_upload_error', { type: 'error', vars: { message } }),
            onSubmit: this._submitSearch,
        });
    }

    private readonly _marketingLocale = this.select((state) => state.i18n.locale);

    override render(): TemplateResult {
        const prefix = this._marketingLocale.value === 'en' ? '/en' : '';
        const t = (key: string) => this.t(key);
        const brand = getPlatformBrandBootstrap();
        const heroWordmark = (brand === undefined || brand === null || typeof brand.platformName !== 'string' ? '' : brand.platformName).toUpperCase();
        return html`
            <div class="hero-container">
                <h1 class="hero-title"><scramble-text .text=${heroWordmark}></scramble-text></h1>

                ${this._renderSearch()}

                <p class="hero-text-left">${unsafeHTML(t('hero.trust_process'))}</p>

                <div class="hero-cta-row">
                    <button type="button" class="hero-cta" @click=${this._handleCTA}>
                        ${t('hero.start_button')}
                    </button>
                    <a href=${prefix + '/products/linnex-agent'} class="hero-cta hero-cta-secondary">
                        ${t('hero.download_agent')}
                    </a>
                </div>

                <p class="hero-text-right">${unsafeHTML(t('hero.evolution'))}</p>

                <span class="hero-scroll-hint">${t('cosmic.scroll_hint')}</span>
            </div>
        `;
    }
}

customElements.define('landing-hero', LandingHero);
