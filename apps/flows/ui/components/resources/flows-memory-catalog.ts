/** Один каталог для выбора нескольких ресурсов. Настройки банка действуют на всю компанию. */
import { css, html, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import type { MemoryPublishRequest, MemoryCatalog, MemoryBankPolicy, MemoryPublication } from '@platform/lib/events/wire/crm.gen.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-segmented-control.js';

function normalizeSearch(value: string): string {
    return value.toLowerCase().replaceAll('ё', 'е').replace(/[\s_–—-]+/gu, ' ').trim();
}

function isPublication(bank: MemoryPublication | MemoryBankPolicy): bank is MemoryPublication {
    return typeof bank.publication_id === 'string';
}

export class FlowsMemoryCatalog extends PlatformElement {
    static i18nNamespace = 'flows';
    static override properties = {
        selected: { attribute: false },
        _draft: { state: true },
        _catalog: { state: true },
        _filter: { state: true },
        _query: { state: true },
        _pending: { state: true },
        _operation: { state: true },
    };
    declare selected: string[];
    private declare _draft: MemoryPublishRequest | null;
    private readonly _publish = this.useOp('crm/memory_publish');
    private readonly _withdraw = this.useOp('crm/memory_withdraw');
    private declare _catalog: MemoryCatalog | null;
    private declare _filter: string;
    private declare _query: string;
    private declare _pending: string;
    private declare _operation: 'load' | 'policy' | 'withdraw' | 'publish' | null;

    private get working(): boolean {
        return this._load.busy || this._policy.busy || this._publish.busy || this._withdraw.busy;
    }

    private get catalogError(): boolean {
        switch (this._operation) {
            case 'load': return !!this._load.error;
            case 'policy': return !!this._policy.error;
            case 'withdraw': return !!this._withdraw.error;
            default: return false;
        }
    }

    private readonly _load = this.useOp('crm/memory_catalog');
    private readonly _policy = this.useOp('crm/memory_policy');

    static override styles = [PlatformElement.styles, css`
        :host([hidden]) { display: none; }
        :host { display: grid; gap: var(--space-3); min-width: 0; }
        .results { display: grid; min-width: 0; gap: var(--space-2); max-height: 48dvh; overflow: auto; }
        article {
            display: grid; gap: var(--space-2); padding: var(--space-3);
            border: 1px solid var(--border-default); border-radius: var(--radius-md);
            background: var(--bg-secondary);
            overflow-wrap: anywhere; min-width: 0;
        }
        article[data-selected] {
            border-color: color-mix(in srgb, var(--accent) 48%, var(--border-default));
            background: color-mix(in srgb, var(--accent) 5%, transparent);
        }
        .heading, .actions, .meta {
            display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap;
        }
        strong { overflow-wrap: anywhere; }
        .heading { font-size: var(--text-sm); font-weight: 600; }
        .heading platform-icon {
            color: var(--accent); flex-shrink: 0;
        }
        .meta, .description { color: var(--text-secondary); font-size: var(--text-sm); line-height: 1.45; }
        .meta { font-size: var(--text-xs); }
        .actions { justify-content: space-between; }
        [role=alert] { color: var(--error); }
    `];

    constructor() {
        super();
        this.selected = [];
        this._filter = 'all';
        this._query = '';
        this._pending = '';
        this._draft = null;
        this._catalog = null;
        this._operation = null;
    }

    override connectedCallback(): void {
        super.connectedCallback();
        void this.refresh();
    }

    private async refresh(): Promise<void> {
        this._operation = 'load';
        const catalog = await this._load.run({});
        if (!this.isConnected || !catalog) return;
        this._catalog = catalog;
        this.emit('catalog-loaded', catalog);
    }

    private async togglePolicy(bank: MemoryBankPolicy): Promise<void> {
        if (this._pending !== bank.namespace) {
            this._pending = bank.namespace;
            return;
        }
        if (this.working) return;
        this._operation = 'policy';
        this._pending = '';
        const policy = await this._policy.run({ namespace: bank.namespace, read_only: !bank.read_only });
        if (!this.isConnected || !policy) return;
        await this.refresh();
    }

    private editEdition(publication?: MemoryPublication): void {
        this._pending = '';
        this._draft = {
            publication_id: publication?.publication_id ?? '',
            title: publication?.title ?? '',
            description: publication?.description ?? '',
            revision: (publication?.revision ?? 0) + 1,
            manifest: { articles: [{ title: '', text: '', source_url: '' }] },
        };
    }

    private async submitEdition(draft: MemoryPublishRequest): Promise<void> {
        if (this.working) return;
        this._operation = 'publish';
        const published = await this._publish.run(draft);
        if (!this.isConnected || !published) return;
        this._draft = null;
        this._pending = '';
        await this.refresh();
    }

    private async withdraw(publication: MemoryPublication): Promise<void> {
        if (this.working) return;
        this._operation = 'withdraw';
        const result = await this._withdraw.run({
            publication_id: publication.publication_id, revision: publication.revision,
        });
        if (!this.isConnected || !result) return;
        this._pending = '';
        await this.refresh();
    }

    private editionForm(draft: MemoryPublishRequest) {
        const articles = draft.manifest.articles;
        const reviewing = this._pending === 'review';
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
                        ${this.t('agent_memory_resource_editor.delete')}
                    </platform-button>` : nothing}
                </article>`)}
                <platform-button variant="secondary" density="compact" ?disabled=${articles.length >= 500}
                    @click=${() => { articles.push({ title: '', text: '', source_url: '' }); this.requestUpdate(); }}>
                    ${this.t('memory_catalog.more')}
                </platform-button>
            `}
            ${this._operation === 'publish' && this._publish.error ? html`<div role="alert">${this.t('memory_catalog.publish_failed')}</div>` : nothing}
            <div class="actions">
                <platform-button density="compact" variant="ghost" ?disabled=${this.working}
                    @click=${() => {
                        if (!reviewing) this._draft = null;
                        this._operation = null;
                        this._pending = '';
                    }}>
                    ${reviewing ? this.t('memory_catalog.back') : this.t('agent_memory_resource_editor.edit_cancel')}
                </platform-button>
                <platform-button density="compact" ?loading=${this._publish.busy} ?disabled=${!complete || this.working}
                    @click=${() => {
                        if (reviewing) void this.submitEdition(draft);
                        else this._pending = 'review';
                    }}>
                    ${reviewing ? this.t('memory_catalog.publish') : this.t('memory_catalog.preview')}
                </platform-button>
            </div>
        `;
    }

    private card(bank: MemoryPublication | MemoryBankPolicy) {
        const published = isPublication(bank);
        const title = published ? bank.title : bank.namespace;
        const address = published ? `publication:${bank.publication_id}` : bank.namespace;
        const selected = this.selected.includes(address);
        const locked = published || bank.read_only;
        const pending = this._pending === address;
        return html`
            <article ?data-selected=${selected} data-address=${address}>
                <div class="heading">
                    <platform-icon name=${published ? 'book-open' : 'brain'} size="17"></platform-icon>
                    ${title}
                </div>
                <div class="meta">
                    ${published
                        ? this.t('memory_catalog.edition', { publisher: bank.publisher_id, revision: String(bank.revision) })
                        : this.t('memory_catalog.company')}
                    ${locked ? html`<platform-icon name="lock" size="13"></platform-icon>${this.t('memory_catalog.locked')}` : nothing}
                </div>
                ${published ? html`<div class="description">${bank.description}</div>` : nothing}
                <div class="actions">
                    ${selected ? html`<span class="meta" data-bank-added>
                        <platform-icon name="check" size="14"></platform-icon>${this.t('memory_catalog.added')}
                    </span>` : html`<platform-button density="compact" data-bank-add
                        variant="secondary" ?disabled=${this.working}
                        @click=${() => this.emit('bank-select', bank)}>
                        ${this.t('memory_catalog.add')}
                    </platform-button>`}
                    ${!published && this._catalog?.can_manage ? html`
                        <platform-button density="compact" variant="ghost" ?disabled=${this.working}
                            @click=${() => this.togglePolicy(bank)}>
                            ${pending ? this.t('memory_catalog.confirm') : locked ? this.t('memory_catalog.unlock') : this.t('memory_catalog.lock')}
                        </platform-button>
                    ` : nothing}
                </div>
                ${published && this._catalog?.can_publish ? html`
                    <div class="actions">
                        <platform-button variant="ghost" density="compact" ?disabled=${this.working} @click=${() => this.editEdition(bank)}>
                            ${this.t('memory_catalog.next')}
                        </platform-button>
                        <platform-button variant="ghost" density="compact" ?disabled=${this.working}
                            @click=${() => { if (pending) void this.withdraw(bank); else this._pending = address; }}>
                            ${pending ? this.t('memory_catalog.confirm') : this.t('memory_catalog.withdraw')}
                        </platform-button>
                    </div>
                    ${pending ? html`<div class="description">${this.t('memory_catalog.withdraw_hint')}</div>
                        <platform-button variant="ghost" density="compact" ?disabled=${this.working} @click=${() => { this._pending = ''; }}>
                            ${this.t('agent_memory_resource_editor.edit_cancel')}
                        </platform-button>` : nothing}
                ` : nothing}
                ${!published && pending ? html`<div class="description">${locked ? this.t('memory_catalog.unlock_hint') : this.t('memory_catalog.lock_hint')}</div>
                    <platform-button density="compact" variant="ghost" @click=${() => { this._pending = ''; }}>
                        ${this.t('agent_memory_resource_editor.edit_cancel')}
                    </platform-button>` : nothing}
            </article>
        `;
    }

    override render() {
        const catalog = this._catalog;
        if (this._draft && catalog?.can_publish) return this.editionForm(this._draft);
        const query = normalizeSearch(this._query);
        const words = query.split(' ');
        const filtered = query !== '' || this._filter !== 'all';
        const results = catalog ? [
            ...(this._filter === 'company' ? [] : catalog.publications),
            ...(this._filter === 'public' ? [] : catalog.banks),
        ].filter(bank => {
            const text = normalizeSearch(isPublication(bank)
                ? [bank.title, bank.description, bank.publication_id, bank.publisher_id].join(' ')
                : bank.namespace);
            return words.every(word => text.includes(word));
        }) : [];
        return html`
            <platform-field type="string" mode="edit" .label=${this.t('memory_catalog.search')}
                .placeholder=${this.t('memory_catalog.placeholder')}
                .value=${this._query} @change=${(event: CustomEvent) => {
                    event.stopPropagation();
                    this._query = event.detail.value ?? '';
                    this._pending = '';
                }}>
            </platform-field>
            <platform-segmented-control full-width density="compact"
                aria-label=${this.t('memory_catalog.choose')}
                .items=${['all', 'public', 'company'].map(value => ({ value, label: this.t(`memory_catalog.${value}`) }))}
                .value=${this._filter} @change=${(event: CustomEvent) => {
                    event.stopPropagation();
                    this._filter = event.detail.value;
                    this._pending = '';
                }}>
            </platform-segmented-control>
            ${this.catalogError ? html`<div role="alert">${this.t('memory_catalog.error')}
                <platform-button variant="ghost" density="compact" @click=${() => this.refresh()}>${this.t('memory_catalog.retry')}</platform-button>
            </div>` : nothing}
            ${this.working ? html`<div class="meta" role="status">${this.t('memory_catalog.loading')}</div>` : nothing}
            ${catalog && !this.working ? html`
                <div class="actions">
                    <span class="meta" role="status">${results.length
                        ? this.t('memory_catalog.found', { count: String(results.length) })
                        : this.t(query ? 'memory_catalog.empty' : `memory_catalog.empty_${this._filter}`)}</span>
                    ${filtered ? html`<platform-button density="compact" variant="ghost" data-reset
                        @click=${() => { this._query = ''; this._filter = 'all'; this._pending = ''; }}>
                        ${this.t('memory_catalog.reset')}
                    </platform-button>` : nothing}
                </div>
            ` : nothing}
            <div class="results">${results.map(bank => this.card(bank))}</div>
            ${catalog?.can_publish ? html`<platform-button variant="secondary" density="compact"
                ?disabled=${this.working} @click=${() => this.editEdition()}>${this.t('memory_catalog.create')}</platform-button>` : nothing}
        `;
    }
}

customElements.define('flows-memory-catalog', FlowsMemoryCatalog);
