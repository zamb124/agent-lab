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
    declare _searchMode: string;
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
                padding: 0;
                box-sizing: border-box;
                display: flex;
                align-items: center;
                justify-content: center;
                min-height: calc(var(--app-vh, 100vh) - 71px);
                position: relative;
            }

            .hero-subtitle {
                display: none;
            }

            .hero-title {
                position: absolute;
                top: 34%;
                left: 50%;
                transform: translate(-50%, -50%);
                font-family: var(--font-display);
                letter-spacing: 0.02em;
                font-weight: 500;
                font-size: clamp(3.5rem, 11vw, 9.5rem);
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

            .hero-image-wrapper {
                display: none;
            }

            .search-shell {
                position: absolute;
                left: 50%;
                top: clamp(480px, calc(var(--app-vh, 100vh) - 260px), 660px);
                bottom: auto;
                transform: translateX(-50%);
                z-index: 24;
                width: min(760px, calc(100% - 40px));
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

            .hero-text-left {
                position: absolute;
                bottom: 235px;
                left: 50px;
                font-family: var(--font-mono);
                font-size: 14px;
                line-height: 1.5;
                letter-spacing: 0.04em;
                text-transform: uppercase;
                color: var(--marketing-cosmic-label);
                max-width: 240px;
                z-index: 3;
            }

            .hero-text-right {
                position: absolute;
                bottom: 235px;
                right: 50px;
                font-family: var(--font-mono);
                font-size: 14px;
                line-height: 1.5;
                letter-spacing: 0.04em;
                text-transform: uppercase;
                color: var(--marketing-cosmic-label);
                max-width: 240px;
                text-align: right;
                z-index: 3;
            }

            .hero-cta-row {
                position: absolute;
                bottom: 38px;
                left: 50%;
                transform: translateX(-50%);
                display: flex;
                flex-wrap: wrap;
                align-items: center;
                justify-content: center;
                gap: 12px;
                z-index: 11;
                max-width: calc(100% - 32px);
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
                background: transparent;
                color: var(--marketing-cosmic-cyan);
                display: inline-flex;
                align-items: center;
                justify-content: center;
            }

            .hero-cta-secondary:hover {
                background: color-mix(in srgb, var(--marketing-cosmic-cyan) 14%, transparent);
                border-color: var(--marketing-cosmic-cyan);
                color: var(--marketing-cosmic-text);
            }
            
            @media (max-width: 768px) {
                .hero-subtitle {
                    position: static;
                    transform: none;
                    margin: 16px auto 0;
                    pointer-events: auto;
                }

                .hero-title {
                    position: static;
                    transform: none;
                    font-size: min(80px, calc((100vw - 32px) / 5.2));
                    line-height: 1.05;
                    max-width: calc(100% - 16px);
                    box-sizing: border-box;
                }
            
                .hero-image-wrapper {
                    max-width: 350px;
                }

                .search-shell {
                    position: static;
                    transform: none;
                    width: 100%;
                    max-width: none;
                    order: 2;
                    border-radius: 24px;
                    padding: 8px;
                    margin: 12px 0 0;
                }

                .search-line {
                    grid-template-columns: 38px minmax(0, 1fr) 42px;
                    min-height: 50px;
                }

                input[type='search'] {
                    height: 48px;
                    font-size: 17px;
                }

                .tool-row {
                    align-items: stretch;
                    flex-direction: column;
                }

                .mode-group {
                    overflow-x: auto;
                    padding-bottom: 2px;
                }

                .side-tools {
                    justify-content: flex-start;
                }

                .file-name {
                    max-width: 180px;
                }
                
                .hero-text-left,
                .hero-text-right {
                    position: static;
                    max-width: 100%;
                    text-align: center;
                    margin: 20px;
                    font-size: 18px;
                }
            
                .hero-cta-row {
                    position: static;
                    transform: none;
                    margin: 20px auto;
                    flex-direction: column;
                    width: min(100%, calc(100vw - 32px));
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
                
                .hero-container {
                    flex-direction: column;
                    justify-content: center;
                    padding: 24px 12px;
                }

                .hero-title {
                    order: 1;
                }

                .hero-subtitle {
                    order: 3;
                }

                .hero-image-wrapper {
                    order: 4;
                }

                .hero-text-left { order: 5; }
                .hero-cta-row { order: 6; }
                .hero-text-right { order: 7; }

                :host-context(html[data-keyboard-visual='1']) .hero-image-wrapper,
                :host-context(html[data-keyboard-visual='1']) .hero-text-left,
                :host-context(html[data-keyboard-visual='1']) .hero-text-right,
                :host-context(html[data-keyboard-visual='1']) .hero-cta-row {
                    display: none;
                }

                :host-context(html[data-keyboard-visual='1']) .hero-title {
                    font-size: min(48px, calc((100vw - 24px) / 5.2));
                    margin-bottom: 4px;
                }

                :host-context(html[data-keyboard-visual='1']) .hero-subtitle {
                    display: none;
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
            
            @media (min-width: 769px) and (max-width: 1439px) {
                .hero-subtitle {
                    top: 62%;
                }

                .hero-title {
                    font-size: min(200px, calc((100vw - 64px) / 5.2));
                    line-height: 1.1;
                }
                
                .hero-image-wrapper {
                    max-width: 800px;
                }
                
                .hero-text-left {
                    left: 30px;
                    bottom: 225px;
                    font-size: 20px;
                    max-width: 220px;
                }
                
                .hero-text-right {
                    right: 30px;
                    bottom: 225px;
                    font-size: 20px;
                    max-width: 220px;
                }
                
                .search-shell {
                    top: clamp(500px, calc(var(--app-vh, 100vh) - 220px), 620px);
                    bottom: auto;
                }

                .hero-cta-row {
                    bottom: 36px;
                }

                .hero-cta {
                    font-size: 16px;
                    padding: 14px 32px;
                }
            }
            
            @media (min-width: 1440px) {
                .hero-subtitle {
                    top: 60%;
                    font-size: clamp(16px, 1.6vw, 22px);
                    max-width: 800px;
                }

                .hero-title {
                    font-size: clamp(200px, 15vw, 320px);
                    line-height: 1.1;
                }
                
                .hero-image-wrapper {
                    max-width: min(900px, 65vw);
                }
                
                .hero-text-left {
                    left: 48px;
                    bottom: 235px;
                    font-size: 22px;
                    max-width: 270px;
                }
                
                .hero-text-right {
                    right: 48px;
                    bottom: 235px;
                    font-size: 22px;
                    max-width: 270px;
                }
                
                .search-shell {
                    top: clamp(520px, calc(var(--app-vh, 100vh) - 230px), 660px);
                    bottom: auto;
                }

                .hero-cta-row {
                    bottom: 40px;
                }

                .hero-cta {
                    font-size: 18px;
                    padding: 14px 28px;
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
            search: `?q=${encodeURIComponent(query)}&mode=${encodeURIComponent(mode)}`,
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

    override render(): TemplateResult {
        const t = (key: string) => this.t(key);
        const brand = getPlatformBrandBootstrap();
        const heroWordmark = (brand === undefined || brand === null || typeof brand.platformName !== 'string' ? '' : brand.platformName).toUpperCase();
        return html`
            <div class="hero-container">
                <h1 class="hero-title"><scramble-text .text=${heroWordmark}></scramble-text></h1>
                <p class="hero-subtitle">${t('hero.subtitle')}</p>

                ${this._renderSearch()}

                <p class="hero-text-left">
                    ${unsafeHTML(t('hero.trust_process'))}
                        </p>

                        <div class="hero-cta-row">
                            <button type="button" class="hero-cta" @click=${this._handleCTA}>
                                ${t('hero.start_button')}
                            </button>
                            <a href="/products/linnex-agent" class="hero-cta hero-cta-secondary">
                                ${t('hero.download_agent')}
                            </a>
                        </div>

                <p class="hero-text-right">
                    ${unsafeHTML(t('hero.evolution'))}
                        </p>

                <span class="hero-scroll-hint">${t('cosmic.scroll_hint')}</span>
            </div>
        `;
    }
}

customElements.define('landing-hero', LandingHero);
