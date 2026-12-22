import { css, html, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-button.js';
import type { MemoryPublication, MemoryPublishRequest } from '@platform/lib/events/wire/networkle.gen.js';

export function createEditionDraft(publication?: MemoryPublication): MemoryPublishRequest {
    return {
        publication_id: publication?.publication_id ?? '',
        title: publication?.title ?? '',
        description: publication?.description ?? '',
        revision: (publication?.revision ?? 0) + 1,
        manifest: { articles: [{ title: '', text: '', source_url: '' }] },
    };
}

/** The editor owns a local draft. Only an explicit confirmation hands a snapshot to the publisher. */
class NetworkleMemoryEdition extends PlatformElement {
    static i18nNamespace = 'platform';
    static override properties = {
        initial: { attribute: false }, busy: { attribute: false }, failed: { attribute: false },
        reviewing: { state: true },
    };
    declare initial: MemoryPublishRequest;
    declare busy: boolean;
    declare failed: boolean;
    private declare reviewing: boolean;
    private draft!: MemoryPublishRequest;

    static override styles = [PlatformElement.styles, css`
        :host, article { display: grid; gap: var(--space-3); min-width: 0; overflow-wrap: anywhere; }
        article { padding: var(--space-3); border: 1px solid var(--border-default);
            border-radius: var(--radius-md); background: var(--bg-secondary); }
        .meta, .description { color: var(--text-secondary); font-size: var(--text-sm); line-height: 1.5; }
        .actions { display: flex; flex-wrap: wrap; justify-content: space-between; gap: var(--space-2); }
        [role=alert] { color: var(--error); }
    `];

    override willUpdate(changed: Map<string, unknown>) {
        super.willUpdate(changed);
        if (changed.has('initial')) {
            this.draft = structuredClone(this.initial);
            this.reviewing = false;
        }
    }

    override render() {
        const draft = this.draft;
        const articles = draft.manifest.articles;
        const reviewing = this.reviewing;
        const complete = /^[a-z0-9][a-z0-9_-]{0,99}$/.test(draft.publication_id)
            && draft.title.trim() && draft.description.trim()
            && articles.every(article => article.title.trim() && article.text.trim()
                && /^https?:\/\/[^\s/]+/.test(article.source_url));
        const field = (label: string, value: string, update: (value: string) => void, multiline = false) =>
            html`<platform-field type=${multiline ? 'text' : 'string'} mode="edit"
                .label=${this.t(`memory_catalog.${label}`)} .value=${value}
                @change=${(event: CustomEvent) => {
                    event.stopPropagation();
                    update(String(event.detail.value ?? ''));
                    this.requestUpdate();
                }}></platform-field>`;
        return html`
            <div class="description">${this.t('memory_catalog.edition_notice')}</div>
            ${reviewing ? html`
                <strong>${draft.title} · ${draft.publication_id} · ${draft.revision}</strong>
                <div class="description">${draft.description}</div>
                ${articles.map(article => html`<article>
                    <strong>${article.title}</strong>
                    <div>${article.text}</div>
                    <div class="meta">${article.source_url}</div>
                </article>`)}
            ` : html`
                ${draft.revision === 1
                    ? field('id', draft.publication_id, value => { draft.publication_id = value.trim(); })
                    : html`<strong>${draft.publication_id} · ${draft.revision}</strong>`}
                ${field('title', draft.title, value => { draft.title = value; })}
                ${field('summary', draft.description, value => { draft.description = value; }, true)}
                ${articles.map((article, index) => html`<article>
                    ${field('article', article.title, value => { article.title = value; })}
                    ${field('content', article.text, value => { article.text = value; }, true)}
                    ${field('url', article.source_url, value => { article.source_url = value.trim(); })}
                    ${articles.length > 1 ? html`<platform-button density="compact" variant="ghost"
                        @click=${() => { articles.splice(index, 1); this.requestUpdate(); }}>
                        ${this.t('memory_catalog.delete')}
                    </platform-button>` : nothing}
                </article>`)}
                <platform-button variant="secondary" density="compact" ?disabled=${articles.length >= 500}
                    @click=${() => { articles.push({ title: '', text: '', source_url: '' }); this.requestUpdate(); }}>
                    ${this.t('memory_catalog.more')}
                </platform-button>
            `}
            ${this.failed && reviewing ? html`<div role="alert">${this.t('memory_catalog.publish_failed')}</div>` : nothing}
            <div class="actions">
                <platform-button density="compact" variant="ghost" ?disabled=${this.busy}
                    @click=${() => {
                        this.reviewing = false;
                        this.emit(reviewing ? 'edit-edition' : 'cancel-edition');
                    }}>
                    ${reviewing ? this.t('memory_catalog.back') : this.t('memory_catalog.cancel')}
                </platform-button>
                <platform-button data-advance density="compact" ?loading=${this.busy} ?disabled=${!complete || this.busy}
                    @click=${() => {
                        if (reviewing) this.emit('publish-edition', structuredClone(draft));
                        else this.reviewing = true;
                    }}>
                    ${reviewing ? this.t('memory_catalog.publish') : this.t('memory_catalog.preview')}
                </platform-button>
            </div>
        `;
    }
}
customElements.define('networkle-memory-edition', NetworkleMemoryEdition);
