import {css, html, nothing} from 'lit';
import {PlatformElement} from '@platform/lib/platform-element/index.js';
import {listPublicGuides, publicGuideUrl, type PublicGuide} from '@platform/lib/utils/public-guides.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/worktracker-work-item-create-modal.js';
import '@platform/lib/components/platform-modal-search-field.js';

export class SyncGuidePicker extends PlatformElement {
    static i18nNamespace = 'sync';
    static override properties = {insert:{attribute:false}};
    declare insert: (link: string) => void;

    static override styles = css`
        :host { display:block; min-width:0; }
        section { background:var(--bg-secondary); border-radius:var(--radius-md);
            padding:var(--space-2); display:grid; gap:var(--space-2); min-width:0; }
        header { display:flex; align-items:center; gap:var(--space-2); }
        platform-modal-search-field { min-width:0; flex:1; }
        .results { overflow:auto; max-height:min(28dvh, 15rem); overscroll-behavior:contain; }
        button { display:block; text-align:start; border:none; width:100%; min-height:44px;
            padding:var(--space-2); border-radius:var(--radius-md); cursor:pointer;
            font:inherit; font-size:var(--text-sm); color:inherit; background:transparent; overflow-wrap:anywhere; }
        button:hover, button:focus-visible { background:var(--accent-subtle); }
        button:focus-visible { outline:2px solid var(--accent); outline-offset:-2px; }
        .actions { display:flex; flex-wrap:wrap; gap:var(--space-2); }
        a { color:var(--accent); overflow-wrap:anywhere; }
        small { color:var(--accent); margin-inline-end:var(--space-2); }
        p { margin:0; color:var(--text-secondary); font-size:var(--text-xs); }
    `;

    private pages: PublicGuide[] = [];
    private query = '';
    private expanded = false;
    private selected: {title:string; url:string} | undefined;
    private pending: AbortController | null = null;
    private error = false;

    override disconnectedCallback() {
        this.pending?.abort();
        super.disconnectedCallback();
    }

    private close() {
        this.pending?.abort();
        this.pending = null;
        this.expanded = false;
        this.selected = undefined;
        this.error = false;
        this.query = '';
        this.pages = [];
        this.focusAfterUpdate('.open');
    }

    private focusAfterUpdate(selector: string) {
        this.requestUpdate();
        void this.updateComplete.then(() => this.renderRoot.querySelector<HTMLElement>(selector)?.focus());
    }

    private async load(guide?: PublicGuide) {
        if (this.pending) return;
        this.expanded = true;
        this.error = false;
        const request = new AbortController();
        const locale = this.platformLocale;
        this.pending = request;
        if (!guide) this.focusAfterUpdate('platform-modal-search-field');
        else this.requestUpdate();
        const current = () => this.isConnected && this.pending === request && this.platformLocale === locale;
        try {
            const signal = AbortSignal.any([request.signal, AbortSignal.timeout(10000)]);
            if (guide) {
                const url = await publicGuideUrl(guide, locale, signal);
                if (current()) {
                    this.selected = {title:guide.title, url};
                    this.focusAfterUpdate('.add-link');
                }
            } else {
                const pages = await listPublicGuides(locale, signal);
                if (current()) this.pages = pages;
            }
        } catch {
            if (current()) this.error = true;
        } finally {
            if (this.pending === request) {
                this.pending = null;
                this.requestUpdate();
            }
        }
    }

    private preview({title, url}: {title:string; url:string}) {
        return html`
            <header>
                <platform-button variant="ghost" class="back" @click=${() => {
                    this.selected = undefined;
                    this.focusAfterUpdate('platform-modal-search-field');
                }}>${this.t('support.guide_back')}</platform-button>
                <platform-button variant="ghost" icon="x" icon-only aria-label=${this.t('chat_view.cancel')}
                    class="close" @click=${this.close}></platform-button>
            </header>
            <a href=${url} target="_blank" rel="noopener noreferrer">${title}</a>
            <div class="actions">
                <platform-button variant="primary" class="add-link" @click=${() => {
                    this.insert(`${title}\n${url}`);
                    this.close();
                }}>${this.t('support.guide_add_link')}</platform-button>
                <platform-button variant="ghost" class="suggest" @click=${() => {
                    this.openModal('worktracker.work_item_create', {
                        initialTitle: `${this.t('support.guide_revision_title')} «${title}»`.slice(0,255),
                        initialDescription: url,
                    });
                }}>${this.t('support.guide_revision')}</platform-button>
            </div>
            <p>${this.t('support.guide_audience')}</p>`;
    }

    override render() {
        if (!this.expanded) return html`<platform-button variant="ghost" class="open" density="compact"
            @click=${() => this.load()}>${this.t('support.guide_insert')}</platform-button>`;
        const terms = this.query.toLowerCase().trim().split(/\s+/);
        const matches = this.pages.filter(page => {
            const text = `${page.service} ${page.title}`.toLowerCase();
            return terms.every(term => text.includes(term));
        });
        return html`<section aria-label=${this.t('support.guide_insert')}
            @keydown=${(event: KeyboardEvent) => {
                if (event.key === 'Escape') {event.stopPropagation(); this.close();}
            }}>
            ${this.selected ? this.preview(this.selected) : html`<header>
                <platform-modal-search-field layout="fill" .value=${this.query}
                    .accessibleName=${this.t('support.guide_search')} .placeholder=${this.t('support.guide_search')}
                    @change=${(event: CustomEvent<{value:string}>) => {
                        this.query = event.detail.value;
                        this.requestUpdate();
                    }}></platform-modal-search-field>
                <platform-button variant="ghost" icon="x" icon-only aria-label=${this.t('chat_view.cancel')}
                    class="close" @click=${this.close}></platform-button>
            </header>
            ${this.error ? html`<p role="alert">${this.t('support.guide_unavailable')}
                <platform-button class="retry" variant="ghost" @click=${() => this.load()}>${this.t('support.retry')}</platform-button>
            </p>` : html`<p role="status">${this.t(this.pending ? 'support.guide_checking' : 'support.guide_hint')}</p>`}
            <div class="results">
                ${!matches.length && !this.error && !this.pending ? html`<p>${this.t('support.guide_empty')}</p>` : nothing}
                ${matches.map(guide => html`<button type="button" ?disabled=${!!this.pending}
                    @click=${() => this.load(guide)}><small>${guide.service}</small>${guide.title}</button>`)}
            </div>`}
        </section>`;
    }
}

customElements.define('sync-guide-picker', SyncGuidePicker);
