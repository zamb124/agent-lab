/** Стартовая страница и её разделы — часть обычного дерева с теми же правами. */
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-empty-state.js';
import { css, html, nothing } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import { sortByInstant } from '@platform/lib/utils/instant.js';
import type { WikiPageSummary } from '@platform/lib/events/wire/wiki.gen.js';
import { formatPlatformDateTime } from '@platform/lib/utils/format-platform-date.js';
import { useWikiPageCreation } from '../_helpers/create-page.js';

const RECENT_LIMIT = 12;

export class WikiHomePage extends PlatformPage {
    static i18nNamespace = 'wiki';

    private readonly _pages = this.useResource('wiki/pages');
    private readonly _creation = useWikiPageCreation(this);
    private readonly _locale = this.select((state) => state.i18n.locale);

    static override styles = [
        PlatformPage.styles,
        css`
            :host {
                display: block;
                height: 100%;
                overflow-y: auto;
                container-type: inline-size;
            }

            .wrap { padding: var(--island-page-inset); }
            .content { max-width: 62rem; margin: var(--space-6) auto; }

            .entry {
                display: flex;
                align-items: center;
                gap: var(--space-3);
                width: 100%;
                padding: var(--space-3);
                color: var(--text-primary);
                background: transparent;
                border: 1px solid transparent;
                border-radius: var(--radius-md);
                text-align: start;
                font: inherit;
                font-size: var(--text-sm);
                cursor: pointer;
            }

            .entry:hover, .entry:focus-visible {
                border-color: var(--wiki-accent);
                background-color: var(--wiki-accent-soft);
            }

            .name { flex: 1; min-width: 0; overflow-wrap: anywhere; }
            .entry platform-icon, time { color: var(--text-secondary); }
            time, .label { font-size: var(--text-xs); }
            .label { font-weight: var(--font-semibold); color: var(--text-secondary); }
            h2 { margin: var(--space-6) 0 var(--space-2); }
            [role=alert] { color: var(--error); overflow-wrap: anywhere; }

            .start {
                position: relative;
                isolation: isolate;
                overflow: hidden;
                padding: var(--space-6);
                min-height: 10rem;
                border: 1px solid var(--wiki-stroke);
                border-radius: var(--radius-lg);
                background: linear-gradient(112deg, var(--wiki-accent-soft), var(--wiki-surface-muted));
            }

            .start .name {
                display: grid;
                gap: var(--space-2);
                padding-right: 28%;
                font-size: var(--text-2xl);
                font-weight: var(--font-semibold);
                letter-spacing: var(--tracking-tight);
            }

            .start svg {
                position: absolute;
                right: 0;
                bottom: 0;
                width: min(42%, 23rem);
                color: var(--wiki-accent);
                mask-image: linear-gradient(to right, transparent, currentColor 42%);
                z-index: -1;
            }

            .children {
                display: grid;
                grid-template-columns: repeat(3, minmax(0, 1fr));
                gap: var(--space-3);
                margin-top: var(--space-3);
                counter-reset: section;
            }

            .section {
                flex-direction: column;
                align-items: stretch;
                justify-content: space-between;
                padding: var(--space-4);
                border-color: var(--glass-border-subtle);
                background: var(--wiki-surface-muted);
                counter-increment: section;
                font-weight: var(--font-medium);
            }

            .index { display: flex; justify-content: space-between; }
            .index::before {
                content: counter(section, decimal-leading-zero);
                font: var(--text-xs) var(--font-mono);
                color: var(--text-secondary);
            }

            @container (max-width: 40rem) {
                .start { padding: var(--space-4); }
                .start .name { font-size: var(--text-xl); padding: 0 0 var(--space-8); }
                .start svg { width: 9rem; }
                .children { grid-template-columns: 1fr; gap: var(--space-2); }
                .section { flex-direction: row; align-items: center; }
                .index { display: contents; }
                .index platform-icon { order: 1; }
                .recent { flex-wrap: wrap; gap: var(--space-2); }
                time { width: 100%; }
            }
        `,
    ];

    private _createRootPage() {
        return this._creation.open();
    }

    private _title(page: WikiPageSummary) {
        return page.title ? page.title : this.t('page.untitled');
    }

    private _start(page: WikiPageSummary, children: WikiPageSummary[]) {
        return html`
            <button type="button" class="entry start" data-wiki-home-page=${page.wiki_page_id}
                @click=${() => this.navigate('wiki_page', { pageId: page.wiki_page_id })}>
                <span class="name">
                    <span class="label">${this.t('home.start')}</span>
                    <span>${page.icon} ${this._title(page)}</span>
                </span>
                <svg viewBox="0 0 360 160" aria-hidden="true" fill="currentColor">
                    <circle cx="254" cy="85" r="71" opacity=".13" />
                    <path d="M235 45 0 119V83L235 41Z" opacity=".18" />
                    <path d="M230 111 238 54H258L266 111Z M232 49H264V54H232Z M233 31 248 19 263 31Z" />
                    <path d="M240 33H256V46H240Z" fill="none" stroke="currentColor" stroke-width="4" />
                    <path d="M249 63V70M248 83V90" stroke="var(--bg-primary)" stroke-width="4" />
                    <path d="M110 160 179 131 199 111 266 102 296 116 360 98V160Z" opacity=".54" />
                    <path d="M0 145Q54 115 129 139T276 136T370 132V160H0Z" opacity=".35" />
                    <path d="M112 33q7 -2 11 4 3 -7 11 -7M150 53q6 -1 9 4 4 -6 10 -6"
                        fill="none" stroke="currentColor" stroke-width="2" />
                </svg>
            </button>
            ${children.length === 0 ? nothing : html`
                <div class="children">
                    ${children.map((child) => html`
                        <button type="button" class="entry section" data-wiki-home-page=${child.wiki_page_id}
                            @click=${() => this.navigate('wiki_page', { pageId: child.wiki_page_id })}>
                            <span class="index" aria-hidden="true"><platform-icon name="chevron-right" size="16"></platform-icon></span>
                            <span class="name">${child.icon} ${this._title(child)}</span>
                        </button>
                    `)}
                </div>
            `}
        `;
    }

    private _content() {
        const pages = this._pages.items;
        if (this._pages.error) return html`<div role="alert">${this._pages.error}</div>`;
        if (pages.length === 0) {
            return this._pages.loading
                ? html`<platform-empty-state loading></platform-empty-state>`
                : html`<platform-empty-state icon="file-text" title=${this.t('home.empty')}
                    hint=${this.t('home.empty_hint')}></platform-empty-state>`;
        }
        const start = pages.find((page) => page.is_start_page);
        const children = start ? pages.filter((page) => page.parent_page_id === start.wiki_page_id).slice(0, 3) : [];
        const others = pages.filter(page => page !== start && !children.includes(page));
        const recent = sortByInstant(others, page => page.updated_at, 'desc').slice(0, RECENT_LIMIT);
        return html`
            ${start ? this._start(start, children) : nothing}
            ${recent.length === 0 ? nothing : html`<h2 class="label">${this.t('home.recent_title')}</h2>`}
            ${recent.map((page) => html`
                <button class="entry recent" type="button" data-wiki-home-page=${page.wiki_page_id}
                    @click=${() => this.navigate('wiki_page', { pageId: page.wiki_page_id })}>
                    ${page.icon ? page.icon : html`<platform-icon name="file-text" size="18"></platform-icon>`}
                    <span class="name">${this._title(page)}</span>
                    <time datetime=${page.updated_at}>${formatPlatformDateTime(page.updated_at, this._locale.value)}</time>
                </button>
            `)}
        `;
    }

    override render() {
        const { busy, error } = this._creation.operation;
        return html`
            <div class="wrap">
                <page-header .title=${this.t('home.title')} .subtitle=${this.t('home.subtitle')}>
                    <platform-button slot="actions" icon="plus"
                        aria-label=${this.t('home.create_page')}
                        variant="primary" data-wiki-home-create .loading=${busy} @click=${this._createRootPage}></platform-button>
                </page-header>
                ${error ? html`<div role="alert">${error}</div>` : nothing}
                <div class="content">${this._content()}</div>
            </div>
        `;
    }
}

customElements.define('wiki-home-page', WikiHomePage);
