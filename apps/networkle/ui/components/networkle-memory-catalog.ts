/** Общий каталог NetWorkle и Flows. Только редактор агента передаёт список подключённых банков. */
import './networkle-memory-allowance.js';
import { createEditionDraft } from './networkle-memory-edition.js';
import './networkle-memory-connect.js';
import { css, html, nothing } from 'lit';
import { namespacesResource } from '../events/resources/namespaces.resource.js';
import { isPublication, memoryBankAddress } from '../_helpers/memory-query.js';
import { repeat } from 'lit/directives/repeat.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import type { MemoryPublishRequest, MemoryCatalog, MemoryBankPolicy, MemoryPublication } from '@platform/lib/events/wire/networkle.gen.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-segmented-control.js';

function normalizeSearch(value: string): string {
    return value.toLowerCase().replaceAll('ё', 'е').replace(/[\s_–—-]+/gu, ' ').trim();
}

export class NetworkleMemoryCatalog extends PlatformElement {
    static i18nNamespace = 'platform';
    static override properties = {
        selected: { attribute: false },
        _expanded: { state: true },
        _draft: { state: true },
        _catalog: { state: true },
        _filter: { state: true },
        _query: { state: true },
        _pending: { state: true },
        _operation: { state: true },
    };
    declare selected?: readonly string[];
    private declare _expanded: string | undefined;
    private declare _draft: MemoryPublishRequest | null;
    private readonly _publish = this.useOp('networkle/memory_publish');
    private readonly _withdraw = this.useOp('networkle/memory_withdraw');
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

    private readonly _load = this.useOp('networkle/memory_catalog');
    private readonly _policy = this.useOp('networkle/memory_policy');

    static override styles = [PlatformElement.styles, css`
        :host([hidden]) { display: none; }
        :host { display: grid; gap: var(--space-3); min-width: 0; }
        :host([standalone]) { container-type: inline-size; gap: var(--space-4); }
        :host([standalone]) networkle-memory-allowance {
            border: 1px solid var(--border-default); border-radius: var(--radius-lg); padding: var(--space-4);
        }
        :host([standalone]) .results { max-height: none; overflow: visible; }
        :host([standalone]) article { padding: var(--space-4); gap: var(--space-3); }
        :host([standalone]) .heading { font-size: var(--text-lg); }
        article[data-open] { border-color: var(--accent); }
        networkle-memory-connect { min-width: 0; border-top: 1px solid var(--border-default); padding-top: var(--space-3); }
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
        this._filter = 'all';
        this._query = '';
        this._pending = '';
        this._draft = null;
        this._catalog = null;
        this._operation = null;
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.useEvent(namespacesResource.events.CREATED, () => { void this.refresh(); });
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
        this._operation = null;
        this._draft = createEditionDraft(publication);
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

    private card(bank: MemoryPublication | MemoryBankPolicy) {
        const published = isPublication(bank);
        const title = published ? bank.title : bank.namespace;
        const address = memoryBankAddress(bank);
        const open = this._expanded === address;
        const selected = this.selected?.includes(address);
        const locked = published || bank.read_only;
        const pending = this._pending === address;
        return html`
            <article ?data-open=${open} ?data-selected=${selected} data-address=${address}>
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
                    <platform-button data-bank-connect density="compact" variant=${open ? 'ghost' : 'secondary'}
                        aria-expanded=${String(open)} @click=${() => {
                            this._expanded = open ? undefined : address;
                            this._pending = '';
                        }}>
                        ${this.t(open ? 'memory_catalog.collapse' : 'memory_catalog.connect')}
                    </platform-button>
                    ${selected === undefined ? nothing : selected ? html`<span class="meta" data-bank-added>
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
                ${open ? html`
                    <networkle-memory-connect start-with-test .bank=${published ? undefined : bank.namespace}
                        .publication=${published ? bank : undefined}></networkle-memory-connect>
                ` : nothing}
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
                            ${this.t('memory_catalog.cancel')}
                        </platform-button>` : nothing}
                ` : nothing}
                ${!published && pending ? html`<div class="description">${locked ? this.t('memory_catalog.unlock_hint') : this.t('memory_catalog.lock_hint')}</div>
                    <platform-button density="compact" variant="ghost" @click=${() => { this._pending = ''; }}>
                        ${this.t('memory_catalog.cancel')}
                    </platform-button>` : nothing}
            </article>
        `;
    }

    override render() {
        const catalog = this._catalog;
        if (this._draft && catalog?.can_publish) return html`
            <networkle-memory-edition .initial=${this._draft} .busy=${this.working}
                .failed=${this._operation === 'publish' && !!this._publish.error}
                @cancel-edition=${() => { this._draft = null; this._operation = null; }}
                @edit-edition=${() => { this._operation = null; }}
                @publish-edition=${(event: CustomEvent<MemoryPublishRequest>) => this.submitEdition(event.detail)}>
            </networkle-memory-edition>`;
        const allowance = catalog && (this._load.lastResult?.allowance ?? catalog.allowance);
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
            ${allowance ? html`<networkle-memory-allowance .allowance=${allowance}></networkle-memory-allowance>` : nothing}
            <platform-field type="string" mode="edit" .label=${this.t('memory_catalog.search')}
                .placeholder=${this.t('memory_catalog.placeholder')}
                .value=${this._query} @change=${(event: CustomEvent) => {
                    event.stopPropagation();
                    this._query = event.detail.value ?? '';
                    this._expanded = undefined;
                    this._pending = '';
                }}>
            </platform-field>
            <platform-segmented-control full-width density="compact"
                aria-label=${this.t('memory_catalog.choose')}
                .items=${['all', 'public', 'company'].map(value => ({ value, label: this.t(`memory_catalog.${value}`) }))}
                .value=${this._filter} @change=${(event: CustomEvent) => {
                    event.stopPropagation();
                    this._filter = event.detail.value;
                    this._expanded = undefined;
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
                        @click=${() => { this._query = ''; this._filter = 'all'; this._pending = ''; this._expanded = undefined; }}>
                        ${this.t('memory_catalog.reset')}
                    </platform-button>` : nothing}
                </div>
            ` : nothing}
            <div class="results">${repeat(results, memoryBankAddress, bank => this.card(bank))}</div>
            ${catalog?.can_publish ? html`<platform-button variant="secondary" density="compact"
                ?disabled=${this.working} @click=${() => this.editEdition()}>${this.t('memory_catalog.create')}</platform-button>` : nothing}
        `;
    }
}

customElements.define('networkle-memory-catalog', NetworkleMemoryCatalog);
