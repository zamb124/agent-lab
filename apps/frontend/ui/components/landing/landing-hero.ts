import { publicSearchUrl, type PublicSearchMode } from '../../_helpers/public-search-route.js';
import { publicSearchStyles, renderPublicSearchForm } from '../public-search-form.js';
/**
 * Hero лендинга — главная секция лендинга
 */
import { html, css } from 'lit';
import { trackPublicGoal } from '../../_helpers/public-analytics.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import {
    setPendingPublicSearchFiles,
} from '../../_helpers/public-search-files.js';
import { markPublicSearchLandingTransition } from '../../_helpers/public-search-transition.js';
import { bindInputVisibleInVisualViewport } from '@platform/lib/utils/ensure-input-visible-in-visual-viewport.js';
import { cosmicTypeStyles } from '@platform/lib/styles/shared/cosmic-marketing.styles.js';
import '@platform/lib/components/platform-icon.js';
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
                display: flex;
                flex-direction: column;
                align-items: center;
                justify-content: center;
                text-align: center;
                max-width: 1080px;
                margin: auto;
                min-height: calc(var(--app-vh, 100vh) - 90px);
                gap: clamp(14px, 2.5vh, 28px);
                box-sizing: border-box;
                padding: var(--space-6) var(--island-page-inset)
                    calc(var(--space-6) + var(--landing-consent-space, 0px));
                position: relative;
            }
            .hero-title {
                margin: 0;
                font: 550 clamp(2.5rem, min(6.5vw, 9.5vh), 5.25rem)/1.07 var(--font-sans);
                letter-spacing: var(--tracking-tight);
                color: var(--marketing-cosmic-text);
                text-wrap: balance;
            }
            .hero-title span {
                display: block;
                color: var(--marketing-cosmic-cyan);
            }
            p {
                margin: 0;
                max-width: 64ch;
                color: var(--marketing-cosmic-text);
                font: 400 clamp(1rem, 1.6vw, 1.3rem)/1.5 var(--font-sans);
                text-wrap: pretty;
            }
            .terms {
                color: color-mix(in srgb, var(--marketing-cosmic-text) 50%, var(--marketing-cosmic-label));
                font-size: var(--text-sm);
                max-width: 80ch;
            }
            .desktop {
                color: var(--marketing-cosmic-text);
                font-size: var(--text-sm);
                text-underline-offset: 4px;
                padding: 8px;
            }
            .search-shell {
                max-width: 720px;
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

            .search-line {
                min-height: 58px;
                display: grid;
                grid-template-columns: var(--control-height) minmax(0, 1fr) var(--control-height);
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
                width: var(--control-height);
                height: var(--control-height);
                border: 0;
                display: grid;
                place-items: center;
                color: var(--marketing-cosmic-bg);
                background: var(--marketing-cosmic-cyan);
                border-radius: var(--radius-full);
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
                width: var(--control-height-compact);
                height: var(--control-height-compact);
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
                width: var(--inline-action-size);
                height: var(--inline-action-size);
                border: 0;
                border-radius: var(--radius-full);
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

            .hero-cta-row {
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
                border-radius: var(--radius-full);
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


            .hero-cta:focus-visible {
                outline: 3px solid var(--marketing-cosmic-text);
                outline-offset: -5px;
                clip-path: none;
            }
            @media (max-width: 768px) {
                .hero-container {
                    gap: var(--space-3);
                    padding-inline: var(--space-4);
                }
                .hero-title { font-size: clamp(1.75rem, 8.5vw, 3rem); }
                .search-shell { padding: var(--space-2); }
                .search-line {
                    grid-template-columns: 38px minmax(0, 1fr) 42px;
                    min-height: 48px;
                }
                input[type='search'] { height: 48px; font-size: 17px; }
                .hero-cta-row {
                    display: grid;
                    grid-template-columns: repeat(2, minmax(0, 1fr));
                    width: 100%;
                    max-width: 430px;
                    gap: var(--space-2);
                }
                .hero-cta {
                    display: grid;
                    place-items: center;
                    padding: 8px;
                    font-size: var(--text-ui);
                    line-height: 1.3;
                    box-sizing: border-box;
                    white-space: normal;
                    min-height: 48px;
                }
                .terms { line-height: 1.4; }
                :host-context(html[data-keyboard-visual='1']) :is(.hero-title, p, .desktop, .hero-cta-row) {
                    display: none;
                }
                :host-context(html[data-keyboard-visual='1']) .hero-container {
                    min-height: 0;
                    padding-block: 12px;
                }
            }
            @media (max-height: 820px) and (min-width: 768px), (max-height: 760px) {
                .hero-container { gap: var(--space-2); padding-top: var(--space-3); }
                .hero-title { font-size: clamp(1.5rem, 6vw, 3rem); }
                .hero-cta { padding-block: 10px; }
                .lead { font-size: var(--text-ui); line-height: 1.35; }
            }
            @media (max-width: 540px) and (max-height: 740px) {
                .lead { order: 1; }
                .terms { order: 2; }
                .desktop { order: 3; }
                .hero-cta { font-size: var(--text-sm); }
            }
            @media (max-width: 370px) {
                .search-icon { display: none; }
                .search-line { grid-template-columns: minmax(0, 1fr) var(--control-height); }
                input[type='search'] { font-size: 16px; }
            }
            @media (prefers-reduced-motion: reduce) {
                .hero-cta:hover { transform: none; }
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

    private _showExample(event: MouseEvent) {
        if (event.metaKey || event.ctrlKey || event.altKey || event.shiftKey || event.button !== 0) return;
        event.preventDefault();
        trackPublicGoal('landing_example_open');
        this.emit('show-example', {});
    }

    _handleCTA = () => {
        trackPublicGoal('landing_start');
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
        return html`
            <div class="hero-container">
                <h1 class="hero-title motion-fade-in">${t('hero.title')} <span>${t('hero.emphasis')}</span></h1>
                <p class="lead">${t('hero.subtitle')}</p>
                ${this._renderSearch()}
                <div class="hero-cta-row">
                    <button type="button" class="hero-cta" @click=${this._handleCTA}>
                        ${t('hero.start_button')}
                    </button>
                    <a href="#example" class="hero-cta hero-cta-secondary" @click=${this._showExample}>
                        ${t('hero.example')}
                    </a>
                </div>
                <p class="terms">${t('hero.terms')}</p>
                <a class="desktop" href=${prefix + '/products/linnex-agent'}>${t('hero.download_agent')}</a>
            </div>
        `;
    }
}

customElements.define('landing-hero', LandingHero);
