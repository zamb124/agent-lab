import { css, html, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import type { MemoryRecallResponse } from '@platform/lib/events/wire/networkle.gen.js';
import { getPlatformBrandBootstrap } from '@platform/lib/utils/platform-brand.js';
import './networkle-memory-code.js';
import { ENTITY_RETRIEVAL_STAGES } from '../_helpers/entity-query.js';
import '@platform/lib/components/platform-price-chip.js';
import { memoryCurl, memorySearch, memoryToolCall, type MemorySearch } from '../_helpers/memory-query.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-button.js';

type SearchResult = { request: MemorySearch; response: MemoryRecallResponse };

export function memoryTypeLabel(host: PlatformElement, raw: unknown): string {
    const type = typeof raw === 'string' ? raw : '';
    return ['fact', 'observation', 'mental_model', 'reference'].includes(type)
        ? host.t('memory_probe.type_' + type, null, 'platform') : type;
}

/** A real read, invoked only by an explicit submit. Never reuse the bus's last result across banks. */
export class NetworkleMemoryProbe extends PlatformElement {
    static i18nNamespace = 'platform';
    static override properties = {
        suspended: { attribute: false },
        config: { attribute: false }, query: { state: true }, result: { state: true }, pending: { state: true },
    };
    declare suspended?: boolean;
    declare config: Readonly<Record<string, unknown>>;
    private declare query: string;
    private declare result: SearchResult | null | undefined;
    private declare pending: boolean;
    private generation = 0;
    private context = '';
    private readonly user = this.select(state => state.auth.user);
    private readonly catalog = this.useOp('networkle/memory_catalog');
    private readonly recall = this.useOp('networkle/recall_memory');
    private readonly read = this.useOp('networkle/memory_read');

    constructor() {
        super();
        this.config = {};
        this.query = '';
        this.pending = false;
    }

    static override styles = [PlatformElement.styles, css`
        :host { display: block; min-width: 0; container-type: inline-size; }
        .probe { display: grid; min-width: 0; gap: var(--space-2); margin-block: var(--space-3); }
        .probe-row, .probe-item-head, .probe-item-channels {
            display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); min-width: 0;
        }
        .probe-row { align-items: flex-end; }
        .probe-field { flex: 1 1 14rem; min-width: 0; }
        .probe-title, .probe-item-name { color: var(--text-primary); font-weight: var(--font-semibold); }
        .probe-title, .probe-item, p { font-size: var(--text-sm); overflow-wrap: anywhere; }
        .probe-title { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2); margin: 0; }
        .probe-title platform-price-chip { margin: 0; }
        .probe-item {
            display: grid; gap: var(--space-2); padding: var(--space-3); margin-top: var(--space-2);
            border: 1px solid var(--glass-border-medium); border-radius: var(--radius-lg);
            background: var(--glass-solid-medium);
        }
        .probe-item-type, .probe-channel { color: var(--accent); font-size: var(--text-xs); }
        .probe-channel { padding: 2px var(--space-2); background: var(--accent-subtle); border-radius: var(--radius-full); }
        p, blockquote { margin: 0; line-height: 1.55; }
        p, small { color: var(--text-secondary); }
        small { font-size: var(--text-xs); overflow-wrap: anywhere; }
        .probe-item-content, blockquote { white-space: pre-wrap; }
        .reuse > :is(small, networkle-memory-code) { display: block; margin-block-start: var(--space-2); }
        details { margin-block-start: var(--space-2); font-size: var(--text-sm); }
        summary, a { color: var(--accent); cursor: pointer; }
        blockquote { margin-block: var(--space-2); border-inline-start: 2px solid var(--accent); padding-inline-start: var(--space-3); }
        @container (width < 22rem) { .probe-button { width: 100%; } }
    `];

    private reset() {
        this.generation++;
        this.pending = false;
        this.result = undefined;
        this.query = '';
    }

    override willUpdate(changed: Map<string, unknown>): void {
        super.willUpdate(changed);
        const config = this.config;
        const context = JSON.stringify([
            this.user.value?.company_id, this.user.value?.user_id, config.namespace, config.publication_id,
            config.revision, config.read_scope, config.capture_scope, config.recall_budget, config.max_tokens,
            config.freshness_days, config.include_sources,
        ]);
        if (context !== this.context) {
            this.context = context;
            this.reset();
        }
    }

    override updated(changed: Map<string, unknown>): void {
        super.updated(changed);
        if (this.suspended !== undefined && changed.has('result')) this.emit('probe-result', this.result?.request ?? null);
    }

    override disconnectedCallback() {
        this.reset();
        super.disconnectedCallback();
    }

    private async submit() {
        const query = this.query.trim();
        if (!query || this.pending) return;
        const request = memorySearch(this.config, query);
        const generation = ++this.generation;
        this.pending = true;
        this.result = undefined;
        try {
            const response = request.operation === 'read'
                ? await this.read.run(request.payload)
                : await this.recall.run(request.payload);
            if (generation !== this.generation) return;
            if (response) void this.catalog.run({});
            if (query === this.query.trim()) this.result = response ? { request, response } : null;
        } finally {
            if (generation === this.generation) this.pending = false;
        }
    }

    private channel(key: string) {
        return ['text', 'semantic', 'graph', 'time'].includes(key) ? this.t('memory_probe.channel_' + key) : key;
    }

    private results({ response, request }: SearchResult) {
        const origin = getPlatformBrandBootstrap()?.apexOrigin ?? location.origin;
        const items = response.items ?? [];
        return html`
            ${items.length ? html`<small>${this.t('memory_probe.count', { count: items.length })}</small>`
                : html`<p class="probe-empty">${this.t('memory_probe.empty')}</p>`}
            ${items.map((item, index) => html`<article class="probe-item">
                <div class="probe-item-head">
                    <small>#${index + 1}</small>
                    <span class="probe-item-type">${memoryTypeLabel(this, item.entity_type)}</span>
                    <strong class="probe-item-name">${item.name}</strong>
                </div>
                <p class="probe-item-content">${item.content}</p>
                ${item.source_excerpt ? html`<details>
                    <summary>${this.t('memory_probe.excerpt')}</summary>
                    <blockquote>${item.source_excerpt}</blockquote>
                </details>` : nothing}
                ${item.source_url && /^https?:\/\//i.test(item.source_url)
                    ? html`<a href=${item.source_url} target="_blank" rel="noopener noreferrer">${this.t('memory_probe.source')} ↗</a>`
                    : nothing}
                <div class="probe-item-channels">
                    ${item.match_types?.map(channel => html`<span class="probe-channel">${this.channel(channel)}</span>`)}
                </div>
            </article>`)}
            <details class="reuse">
                <summary>${this.t('memory_probe.reuse')}</summary>
                <small>${this.t('memory_probe.share_hint')}</small>
                <networkle-memory-code .format=${'api'} .text=${memoryCurl(origin, request)}></networkle-memory-code>
                <networkle-memory-code .format=${'tool'} .text=${memoryToolCall(request)}></networkle-memory-code>
            </details>
            ${response.recall_mission ? html`<details>
                <summary>${this.t('memory_probe.mission')}</summary>
                <p>${response.recall_mission}</p>
            </details>` : nothing}
        `;
    }

    override render() {
        if (this.suspended) return nothing;
        return html`<section class="probe">
            <h3 class="probe-title">${this.t('memory_probe.title')}
                ${typeof this.config.namespace === 'string' && this.config.namespace.trim()
                    ? html`<platform-price-chip action="retrieval" .retrieval=${ENTITY_RETRIEVAL_STAGES}></platform-price-chip>`
                    : nothing}
            </h3>
            <small>${this.t('memory_probe.cost')}</small>
            <div class="probe-row">
                <platform-field class="probe-field probe-input" type="string" mode="edit"
                    .label=${this.t('memory_probe.query_label')}
                    .placeholder=${this.t('memory_probe.placeholder')}
                    .value=${this.query}
                    @change=${(event: CustomEvent) => {
                        event.stopPropagation();
                        this.query = event.detail.value;
                        this.result = undefined;
                    }}
                    @keydown=${(event: KeyboardEvent) => {
                        if (event.key !== 'Enter' || event.isComposing) return;
                        event.preventDefault();
                        event.stopPropagation();
                        void this.submit();
                    }}></platform-field>
                <platform-button class="probe-button" density="compact" .loading=${this.pending}
                    .disabled=${this.pending || !this.query.trim()} @click=${this.submit}>
                    ${this.t('memory_probe.run')}
                </platform-button>
            </div>
            <div aria-live="polite" aria-busy=${String(this.pending)}>
                ${this.result === null ? html`<p role="alert">${this.t('memory_probe.error')}</p>`
                    : this.result ? this.results(this.result) : nothing}
            </div>
        </section>`;
    }
}
customElements.define('networkle-memory-probe', NetworkleMemoryProbe);
