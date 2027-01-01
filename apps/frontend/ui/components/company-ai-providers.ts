import '@platform/lib/components/layout/page-header.js';
import { css, html, nothing, type PropertyValues } from 'lit';
import { keyed } from 'lit/directives/keyed.js';
import { companyQuotes } from '@platform/lib/utils/company-prices.js';
import './company-provider-keys.js';
import type { CompanyConnection } from './company-provider-keys.js';
import { privateWsPayload } from '@platform/lib/events/factories/async-op.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { providerNetwork, type NetworkEdit, type NetworkFeedback } from './provider-network.js';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';
import { isPlainRecord, recordField } from '@platform/lib/events/payload.js';
import { displayText, arrayField, missingAsNull } from '../_helpers/settings-values.js';
import '@platform/lib/components/platform-empty-state.js';
import '@platform/lib/components/platform-button.js';
import { createSelector } from '@platform/lib/events/selectors.js';
import type { PlatformBusState } from '@platform/lib/events/bus-state.js';
import {
    completeFallbacks, fallbackDrafts, isModelIdentifier, matchesFallbackPayer, usesCompanyConnection,
    providerSettingsPath, providerSettingsRoute, PROVIDER_SETTINGS_PATH,
} from '@platform/lib/components/llm/model-choice.js';
import { taskPaymentBadge } from '@platform/lib/components/llm/llm-config-editor.js';
import '@platform/lib/components/llm/llm-context-editor.js';

const taskIcons: Record<string, string> = {
    llm_chat: 'message-square', llm_summarize: 'file-text', llm_format_markdown: 'text-fields',
    llm_codegen: 'code', llm_vision: 'eye', image_gen: 'image', image_edit: 'file-pen',
    embedding: 'database', rerank: 'list', voice_stt: 'microphone', voice_tts: 'volume-up', voice_vad: 'activity',
};

function connectionRows(value: unknown): CompanyConnection[] {
    if (!Array.isArray(value)) return [];
    return value.filter((row): row is CompanyConnection => isPlainRecord(row)
        && typeof row.provider === 'string' && typeof row.label === 'string'
        && typeof row.ref === 'string' && typeof row.version === 'string'
        && typeof row.key_masked === 'string' && (row.base_url === null || typeof row.base_url === 'string'));
}

export class CompanyAiProviders extends PlatformElement {
    static override styles = css`
            :host { display: block; container-type: inline-size; color: var(--text-primary); font-family: var(--font-sans); overflow-wrap: anywhere; line-height: var(--leading-normal); }
            a { display: inline-flex; align-items: center; min-height: 48px; color: var(--accent); overflow-wrap: anywhere; max-width: 100%; }
            .focused-task { max-width: 44rem; margin-top: var(--space-2); }
            .focused-task .header { margin-bottom: var(--space-3); }
            section { margin-block: var(--space-5); }
            section > .header {
                display: flex; align-items: center; flex-wrap: wrap; justify-content: space-between; gap: var(--space-2);
            }
            h3 { margin: 0; font-size: var(--text-base); color: var(--text-primary); }
            .section-help { color: var(--text-secondary); font-size: var(--text-sm); margin-block: var(--space-2) var(--space-3); max-width: 80ch; }
            .task-list {
                border: 1px solid var(--glass-border-medium); border-radius: var(--radius-lg);
                background: var(--glass-tint-subtle);
            }
            .task + .task { border-top: 1px solid var(--glass-border-subtle); }
            .task summary {
                list-style: none; display: grid; align-items: center; cursor: pointer; min-width: 0;
                grid-template-columns: minmax(0, 1fr) minmax(0, 1.4fr) minmax(0, .7fr) auto;
                padding: var(--space-3) var(--space-4); gap: var(--space-2) var(--space-3);
                font-size: var(--text-sm); min-height: var(--control-min-tap-target); box-sizing: border-box;
            }
            .task summary::-webkit-details-marker { display: none; }
            .task:first-child summary { border-start-start-radius: var(--radius-lg); border-start-end-radius: var(--radius-lg); }
            .task:last-child:not([open]) summary { border-end-start-radius: var(--radius-lg); border-end-end-radius: var(--radius-lg); }
            .task summary:hover, .task[open] summary { background: var(--accent-subtle); }
            .task summary:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
            .task .name { display: flex; align-items: center; gap: var(--space-3); font-weight: var(--font-semibold); }
            .task .name platform-icon { color: var(--text-secondary); flex: none; }
            .task[open] .name platform-icon { color: var(--accent); }
            .task .payer .key-name { font-weight: var(--font-semibold); }
            .task summary:hover { text-decoration: none; }
            .task summary:hover .name { color: var(--accent); }
            .task .payer.free { background: color-mix(in srgb, var(--success) 9%, transparent); }
            .task .choice { color: var(--text-secondary); display: flex; gap: var(--space-1); flex-wrap: wrap; align-items: baseline; }
            .task .choice strong { color: var(--text-primary); font-weight: var(--font-medium); }
            .task .payer {
                justify-self: end; padding: var(--space-1) var(--space-2); border-radius: var(--radius-full);
                background: var(--glass-tint-medium); color: var(--text-secondary); font-size: var(--text-xs);
                font-weight: var(--font-medium); max-width: 100%; box-sizing: border-box;
            }
            .task .payer.byok { color: var(--accent); background: var(--accent-subtle); }
            .task .payer.free { color: var(--success); }
            .task > summary::after { color: var(--text-secondary); }
            .task[open] > summary::after { color: var(--accent); }
            .task .capability-card { border: 0; background: transparent; padding: var(--space-3) var(--space-4) var(--space-4); }
            .task .capability-card .header { display: none; }
            .connection-choice { display: flex; gap: var(--space-2); flex-wrap: wrap; align-items: end; }
            .connection-choice platform-field { flex: 1 1 15rem; min-width: 0; }
            .connection-choice platform-button { max-width: 100%; }
            .task, provider-network, .focused-task .capability-card { scroll-margin-block: var(--space-4); }
            @container (max-width: 45rem) {
                .task summary { grid-template-columns: minmax(0, 1fr) auto; gap: var(--space-1); padding: var(--space-3); }
                .task .choice, .task .payer { margin-inline-start: calc(1rem + var(--space-3)); }
                .task .choice, .task .payer { grid-column: 1; justify-self: start; font-size: var(--text-xs); }
                .task > summary::after { grid-column: 2; grid-row: 1 / 3; }
                .task .capability-card { padding: var(--space-2); }
            }
            dl { display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 3fr); gap: var(--space-1); margin: var(--space-2) 0; }
            dt { color: var(--text-secondary); }
            dd { margin: 0; color: var(--text-primary); font-family: var(--font-mono); overflow-wrap: anywhere; }
            .capability-card {
                padding: var(--space-3);
                background: var(--glass-solid-subtle);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-md);
                display: flex; flex-direction: column; gap: var(--space-2);
                min-width: 0;
            }
            .capability-card .header {
                display: flex; align-items: center; justify-content: space-between; gap: var(--space-2);
            }
            .capability-card h4 {
                margin: 0;
                font-size: var(--text-sm);
                font-weight: var(--font-semibold);
                color: var(--text-primary);
            }
            .capability-card .desc { color: var(--text-secondary); font-size: var(--text-xs); }
            .capability-card .actions { display: flex; justify-content: flex-end; gap: var(--space-2); }

            .context-card {
                padding: var(--space-3);
                background: var(--glass-solid-subtle);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-md);
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                min-width: 0;
            }
            .context-card .context-actions {
                display: flex;
                justify-content: flex-end;
                gap: var(--space-2);
                flex-wrap: wrap;
            }

            .custom-provider-card {
                display: grid;
                grid-template-columns: minmax(0, 1fr) auto;
                gap: var(--space-2) var(--space-3);
                align-items: start;
                padding: var(--space-3);
                background: var(--glass-solid-subtle);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-lg);
                font-size: var(--text-xs);
            }
            .custom-provider-card .meta { min-width: 0; display: flex; flex-direction: column; gap: var(--space-1); }
            .custom-provider-card .identity {
                display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2);
            }
            .custom-provider-card .billing-mode {
                font-weight: var(--font-semibold); color: var(--accent);
                padding: var(--space-1) var(--space-2); border-radius: var(--radius-full);
                background: color-mix(in srgb, var(--accent) 10%, transparent);
            }
            .custom-provider-card dl {
                border-block: 1px solid var(--glass-border-subtle); padding-block: var(--space-2);
            }
            .custom-provider-card .title-line {
                font-weight: var(--font-semibold);
                color: var(--text-primary);
                font-size: var(--text-sm);
                overflow-wrap: anywhere;
            }
            .custom-provider-card .ref-line {
                font-family: var(--font-mono);
                color: var(--text-secondary);
                word-break: break-all;
            }
            .custom-provider-card .url-line {
                font-family: var(--font-mono);
                color: var(--text-primary);
                word-break: break-all;
            }

            .custom-provider-card .key-line { color: var(--text-secondary); }
            .custom-provider-card .actions { display: flex; flex-wrap: wrap; gap: var(--space-1); justify-content: flex-end; }

            @container (max-width: 38rem) {
                dl { grid-template-columns: minmax(0, 1fr); }
                .custom-provider-card { grid-template-columns: minmax(0, 1fr); }
                .custom-provider-card .actions { justify-content: flex-start; }
            }
    `;

    static override properties = {
        _capabilityDrafts: { state: true },
        _llmContextDraft: { state: true },
        _contextFlow: { state: true },
        _contextParent: { state: true },
        _flowNames: { state: true },
        routerPage: { type: Boolean, attribute: 'router-page' },
        _ready: { state: true },
        _network: { state: true },
        _feedback: { state: true },
        _selected: { state: true },
        _expanded: { state: true },
    };
    declare _capabilityDrafts: Record<string, Record<string, unknown>>;
    declare private _contextFlow: string;
    declare private _contextParent: Record<string, unknown> | null;
    declare private _flowNames: Map<string, string>;
    declare _llmContextDraft: Record<string, unknown> | null;
    declare routerPage: boolean;
    declare _ready: boolean;
    declare _network: ReturnType<typeof providerNetwork>;
    declare _feedback: NetworkFeedback | null;
    declare private _selected: string | null;
    declare private _expanded: string | null;
    private _connections: CompanyConnection[] = [];
    private _returnTo: { task: string; provider: string; label?: string } | null = null;
    private readonly _session = this.select(state => state.auth);
    private readonly _prices = this.useOp('frontend/billing_quotes');
    private readonly _balanceLoad = this.useOp('frontend/provider_balances_load');
    private readonly _networkPut = this.useOp('frontend/ai_provider_network_put');
    private readonly _aiLoad = this.useOp('frontend/ai_providers_load');
    private readonly _capPut = this.useOp('frontend/ai_provider_capability_put');
    private readonly _capDelete = this.useOp('frontend/ai_provider_capability_delete');
    private readonly _resolveParent = this.useOp('flows/llm_context_resolve_parent');
    private readonly _flowCatalog = this.useOp('flows/flows_list');
    private readonly _contextPut = this.useOp('frontend/ai_provider_llm_context_put');
    private readonly _contextDelete = this.useOp('frontend/ai_provider_llm_context_delete');
    private readonly _customDelete = this.useOp('frontend/ai_custom_provider_delete');

    private readonly _connection = this.select(createSelector(
        [(state: Readonly<PlatformBusState>) => state.router.search],
        search => providerSettingsRoute(String(search)),
    ));
    private readonly _admin = this.select(state => state.auth.user?.canAdmin === true);
    private readonly _company = this.select(state => state.auth.user?.company_id);
    private _loadedCompany: string | null = null;
    private _lastSeededAiRef: unknown;

    constructor() {
        super();
        this._capabilityDrafts = {};
        this._contextFlow = '';
        this._contextParent = null;
        this._flowNames = new Map();
        this._llmContextDraft = null;
        this._ready = false;
    }

    override willUpdate(changed: PropertyValues<this>) {
        super.willUpdate(changed);
        const company = this._admin.value ? this._company.value ?? null : null;
        if (company !== this._loadedCompany) {
            this._loadedCompany = company;
            this._ready = false;
            this._capabilityDrafts = {};
            this._contextFlow = '';
            this._contextParent = null;
            this._flowNames = new Map();
            this._llmContextDraft = null;
            this._lastSeededAiRef = null;
            this._network = null;
            this._connections = [];
            this._selected = null;
            this._expanded = null;
            this._returnTo = null;
            this._feedback = null;
            if (company) void this._reload();
            return;
        }
        const ai = this._aiLoad.lastResult;
        if (this._ready && isPlainRecord(ai) && ai !== this._lastSeededAiRef) {
            this._lastSeededAiRef = ai;
            const network = providerNetwork(ai.network);
            const previous = this._network;
            if (previous && network) {
                const added = network.providers.find(row => row.provider.startsWith('custom:')
                    && !previous.providers.some(item => item.provider === row.provider));
                if (added) this._selected = added.provider;
            }
            this._network = network;
            this._connections = connectionRows(ai.connections);
            if (this._network && !this._network.system && this._connections.length) {
                void this._balanceLoad.run();
            }
            this._resumeTask();
            this._feedback = null;
        }
    }

    override disconnectedCallback() {
        if (this._connections.length && !this._network?.system) this._balanceLoad.close(null);
        super.disconnectedCallback();
    }

    private async _reload() {
        const company = this._loadedCompany;
        const data = await this._aiLoad.run({ public_host: window.location.host });
        if (company === this._loadedCompany) this._ready = data !== null;
    }

    private async _remove(provider_id: string, name: string) {
        const company = this._loadedCompany;
        if (await platformConfirm(this.t('router_console.remove_provider', { name }), {
            variant: 'danger',
            title: this.t('settings_page.ai_providers.delete_custom'),
            confirmText: this.t('settings_page.ai_providers.delete_custom'),
            cancelText: this.t('api_key_modal.cancel'),
            confirmVariant: 'danger',
        }) && company === this._loadedCompany && !this._customDelete.busy) {
            await this._customDelete.run({ provider_id });
        }
    }

    private _draftKey(task: string) {
        return this.routerPage && this._connection.value.builtin !== null ? task + '/' + this._connection.value.builtin : task;
    }

    _capabilityDraft(cap: Record<string, unknown>): Record<string, unknown> {
        if (typeof cap.capability !== 'string' || cap.capability.length === 0) {
            throw new Error('settings: capability name required');
        }
        const saved = this._capabilityDrafts[this._draftKey(cap.capability)];
        if (saved !== undefined) return saved;
        const builtin = this.routerPage ? this._connection.value.builtin : null;
        if (builtin && builtin !== cap.provider) return { provider: builtin, model: '', connection_ref: '' };
        return {
            provider: displayText(cap.provider),
            connection_ref: displayText(cap.connection_ref),
            base_url: displayText(cap.base_url),
            model: displayText(cap.model),
            folder_id: displayText(cap.folder_id),
            voice: cap.voice,
            language: cap.language,
            sample_rate: cap.sample_rate,
            extra_request_headers: cap.extra_request_headers,
            fallback_models: cap.fallback_models,
            dimension: missingAsNull(cap.dimension),
            mrl_output_dimension: missingAsNull(cap.mrl_output_dimension),
        };
    }

    _onCapabilityChange(capName: string, e: CustomEvent) {
        if (!isPlainRecord(e.detail) || !isPlainRecord(e.detail.config)) {
            return;
        }
        this._capabilityDrafts = {
            ...this._capabilityDrafts,
            [this._draftKey(capName)]: { ...e.detail.config },
        };
    }

    private _draftOrigin(cap: Record<string, unknown>, draft: Record<string, unknown>) {
        if (!isModelIdentifier(draft.provider)) return null;
        if (usesCompanyConnection(draft.provider) || draft.connection_ref) return 'company';
        if (cap.kind !== 'voice' && displayText(draft.base_url).trim()) return 'company';
        return 'platform';
    }

    private _canSaveCapability(capability: string, cap: Record<string, unknown>): boolean {
        const draft = this._capabilityDrafts[this._draftKey(capability)];
        if (!draft || !isModelIdentifier(draft.provider)) return false;
        if (capability.startsWith('llm_') && !isModelIdentifier(draft.model)) return false;
        if (draft.connection_ref && !this._connections.some(row => row.provider === draft.provider && row.ref === draft.connection_ref)) {
            return false;
        }
        const entries = fallbackDrafts(draft.fallback_models);
        const company = this._draftOrigin(cap, draft) === 'company';
        return completeFallbacks(entries) && entries.every(entry => entry.provider && matchesFallbackPayer(entry.provider, company));
    }

    async _saveCapability(capability: string, cap: Record<string, unknown>) {
        const key = this._draftKey(capability);
        const draft = this._capabilityDrafts[key];
        if (!draft || !this._canSaveCapability(capability, cap)) {
            return;
        }
        const body: Record<string, unknown> = { capability, provider: draft.provider };
        body.connection_ref = displayText(draft.connection_ref);
        for (const field of ['base_url', 'model', 'dimension', 'mrl_output_dimension', 'folder_id',
            'voice', 'language', 'sample_rate']) {
            const value = draft[field];
            if (value !== undefined && value !== null && value !== '' && value !== false) body[field] = value;
        }
        if (Array.isArray(draft.fallback_models) && draft.fallback_models.length > 0) {
            body.fallback_models = draft.fallback_models;
        }
        const payload = draft.extra_request_headers
            ? privateWsPayload(body, { extra_request_headers: draft.extra_request_headers }) : body;
        if (await this._capPut.run(payload) !== null && draft === this._capabilityDrafts[key]) {
            this._discardDraft(key);
        }
    }

    async _clearCapability(capability: string) {
        const key = this._draftKey(capability);
        const draft = this._capabilityDrafts[key];
        if (await this._capDelete.run({ capability }) !== null && draft === this._capabilityDrafts[key]) {
            this._discardDraft(key);
        }
    }

    private _discardDraft(capability: string) {
        const next = { ...this._capabilityDrafts };
        delete next[capability];
        this._capabilityDrafts = next;
    }

    private async _loadContextFlows() {
        const company = this._loadedCompany;
        const names = new Map<string, string>();
        let offset = 0;
        while (company && company === this._loadedCompany) {
            const page = await this._flowCatalog.run({ offset, limit: 500 });
            if (!page || company !== this._loadedCompany) return;
            for (const item of page.items) names.set(item.flow_id, item.name);
            offset += page.items.length;
            if (!page.items.length || offset >= page.total) break;
        }
        if (company === this._loadedCompany) this._flowNames = names;
    }

    private async _selectContextScope(flow: string, defaults: Record<string, unknown>) {
        if (this._resolveParent.busy) return;
        this._contextParent = null;
        if (flow && this._llmContextDraft) {
            // Resolve unsaved company values through exactly the same profile/lock path as a published flow.
            const draft = this._llmContextDraft;
            const result = await this._resolveParent.run({ company_draft: defaults });
            if (draft !== this._llmContextDraft || !result) return;
            this._contextParent = result.resolved;
        }
        this._contextFlow = flow;
    }

    private async _saveLlmContext(config: Record<string, unknown>) {
        if (this._contextDelete.busy || this._contextPut.busy) return;
        const draft = this._llmContextDraft;
        const result = await (Object.keys(config).length ? this._contextPut.run(config) : this._contextDelete.run());
        if (result !== null && this._llmContextDraft === draft) {
            this._llmContextDraft = null;
            this._contextParent = null;
        }
    }

    _renderLlmContextCard(data: Record<string, unknown>) {
        const info = isPlainRecord(data.llm_context) ? data.llm_context : {};
        const configured = info.configured === true;
        const config = this._llmContextDraft ?? (isPlainRecord(info.config) ? info.config : {});
        const busy = this._contextDelete.busy || this._contextPut.busy;
        const catalog = isPlainRecord(data.catalog) ? data.catalog : {};
        const models = Array.isArray(catalog.llm_summarize) ? catalog.llm_summarize : [];
        const groups = models.filter(isPlainRecord).map(provider => ({
            provider, models: Array.isArray(provider.models) ? provider.models : [],
        }));
        const flows = isPlainRecord(config.flow_overrides) ? config.flow_overrides : {};
        const flow = this._contextFlow;
        const { flow_overrides: _overrides, ...defaults } = config;
        const ids = new Set([...Object.keys(flows), ...this._flowNames.keys(), ...(flow ? [flow] : [])]);
        const scoped = flows[flow];
        const patch = flow ? (isPlainRecord(scoped) ? scoped : {}) : defaults;
        const inherited = flow ? this._contextParent ?? info.resolved : info.inherited;
        const change = (next: Record<string, unknown>) => {
            const overrides = new Map(Object.entries(flows));
            if (flow) {
                if (Object.keys(next).length) overrides.set(flow, next);
                else overrides.delete(flow);
            }
            this._llmContextDraft = {
                ...(flow ? defaults : next),
                ...(overrides.size ? { flow_overrides: Object.fromEntries(overrides) } : {}),
            };
        };
        return html`
            <section>
                <h3>${this.t('settings_page.ai_providers.section_context')}</h3>
                <div class="section-help">${this.t('settings_page.ai_providers.section_context_help')}</div>
                <div class="context-card">
                    <div class="two-col">
                        <platform-field type="enum" mode="edit" .label=${this.t('settings_page.ai_providers.context_scope')}
                            .value=${flow} .config=${{ values: [
                                { value: '', label: this.t('settings_page.ai_providers.context_all') },
                                ...Array.from(ids, value => ({
                                    value, label: this._flowNames.has(value) ? `${this._flowNames.get(value)} · ${value}` : value,
                                })),
                            ] }}
                            @change=${(e: CustomEvent<{value: string}>) => { void this._selectContextScope(e.detail.value ?? '', defaults); }}></platform-field>
                        <platform-button variant="ghost" ?disabled=${this._flowCatalog.busy}
                            @click=${() => this._loadContextFlows()}>
                            ${this.t('settings_page.ai_providers.context_catalog')}
                        </platform-button>
                    </div>
                    ${this._resolveParent.error ? html`<p role="alert">${this.t('settings_page.ai_providers.context_invalid')}</p>` : nothing}
                    ${flow ? html`<div class="section-help">${this.t('settings_page.ai_providers.context_override', { flow: this._flowNames.get(flow) ?? flow })}</div>` : nothing}
                    <platform-llm-context-editor
                        .config=${patch}
                        .company=${!flow}
                        .modelLocked=${!!flow && defaults.lock_summary_model === true}
                        .summaryModels=${groups}
                        .resolved=${isPlainRecord(inherited) ? inherited : {}}
                        .profiles=${Array.isArray(info.profiles) ? info.profiles : []}
                        .budgets=${Array.isArray(info.budgets) ? info.budgets : []}
                        @change=${(e: CustomEvent) => {
                            if (isPlainRecord(e.detail) && isPlainRecord(e.detail.config)) {
                                change(e.detail.config);
                            }
                        }}
                    ></platform-llm-context-editor>
                    <div class="context-actions">
                        <platform-button
                            variant="ghost"
                            ?disabled=${busy || (!configured && !Object.keys(config).length)}
                            @click=${() => change({})}
                        >
                            ${this.t('settings_page.ai_providers.clear_context')}
                        </platform-button>
                        <platform-button
                            ?disabled=${busy}
                            @click=${() => this._saveLlmContext(config)}
                        >
                            ${this.t('settings_page.ai_providers.save_context')}
                        </platform-button>
                    </div>
                </div>
            </section>
        `;
    }

    _renderCapabilityCard(cap: Record<string, unknown>, catalog: Record<string, unknown>) {
        const draft = this._capabilityDraft(cap);
        const capabilityName = cap.capability;
        if (typeof capabilityName !== 'string' || capabilityName.length === 0) {
            throw new Error('settings: capability name required');
        }
        const providerCatalog = arrayField(catalog[capabilityName], `settings: catalog.${capabilityName}`);
        const platformModel = this._platformModelForCapability(cap, draft);
        const sameProvider = draft.provider === cap.provider;
        const provider = providerCatalog.find(item => isPlainRecord(item) && item.value === draft.provider);
        return html`
            <div class="capability-card" tabindex="-1">
                <div class="header">
                    <h4>${this.t(`settings_page.ai_providers.cap_${cap.capability}`)}</h4>
                </div>
                <div class="desc">${this.t(`settings_page.ai_providers.cap_${cap.capability}_help`)}</div>
                <platform-llm-config-editor
                    .capability=${cap.capability}
                    .config=${draft}
                    .providerCatalog=${providerCatalog}
                    .platformModel=${platformModel}
                    .costOrigin=${this._draftOrigin(cap, draft)}
                    .clearable=${sameProvider && cap.configured}
                    .providerFixed=${this.routerPage && this._connection.value.builtin !== null}
                    @change=${(e: CustomEvent) => this._onCapabilityChange(capabilityName, e)}
                    @clear-override=${() => this._clearCapability(capabilityName)}
                >
                    ${isPlainRecord(provider) && provider.byok_allowed !== false && provider.kind === 'platform'
                        ? this._connectionChoice(capabilityName, draft) : nothing}
                </platform-llm-config-editor>
                <div class="actions">
                    <platform-button ?disabled=${this._capPut.busy || !this._canSaveCapability(capabilityName, cap)} @click=${() => this._saveCapability(capabilityName, cap)}>
                        ${this.t('settings_page.ai_providers.save_capability')}
                    </platform-button>
                </div>
            </div>
        `;
    }

    _platformModelForCapability(cap: Record<string, unknown>, draft: Record<string, unknown>) {
        const platformModel = displayText(cap.platform_default_model);
        if (platformModel.length === 0) {
            return '';
        }
        const platformProvider = displayText(cap.platform_default_provider);
        if (draft.provider === platformProvider && draft.model === platformModel) return '';
        return platformProvider ? `${platformProvider} · ${platformModel}` : platformModel;
    }

    _openCustomProviderModal(availableCapabilities: string[], initialProvider: Record<string, unknown> | null = null) {
        this.openModal('frontend.ai_custom_provider_create', {
            initialProvider, availableCapabilities, initialCapability: this.routerPage ? this._connection.value.task : null,
        });
    }

    private _providerCard(provider: unknown, capabilities: string[]) {
        if (!isPlainRecord(provider) || typeof provider.id !== 'string' || !provider.id) {
            throw new Error('settings: custom provider ID required');
        }
        const id = provider.id;
        const title = displayText(provider.label) || id;
        const models = recordField(provider.model_by_capability, 'settings: model_by_capability');
        const tasks = arrayField(provider.capabilities, 'settings: provider capabilities').map(String);
        return html`<div class="custom-provider-card">
            <div class="meta">
                <div class="identity">
                    <div class="title-line">${this.routerPage && this._connection.value.providerId === id
                        ? title : html`<a href=${providerSettingsPath(null, 'custom:' + id)}>${title}</a>`}</div>
                    <span class="billing-mode">${this.t('router_console.byok')}</span>
                </div>
                <div class="ref-line">custom:${id}</div>
                <div class="url-line">${displayText(provider.base_url)}</div>
                <dl>${tasks.map(task => html`
                    <dt>${this.t(`settings_page.ai_providers.cap_${task}`)}</dt>
                    <dd>${displayText(models[task]) || '—'}</dd>
                `)}</dl>
                <div class="key-line">${this.t('settings_page.ai_providers.custom_key')} · ${displayText(provider.key_masked) || '—'}</div>
            </div>
            <div class="actions">
                <platform-button variant="secondary" @click=${() => this._openCustomProviderModal(capabilities, provider)}>
                    ${this.t('settings_page.ai_providers.edit_custom')}
                </platform-button>
                <platform-button variant="danger" ?disabled=${this._customDelete.busy} @click=${() => this._remove(id, title)}>
                    ${this.t('settings_page.ai_providers.delete_custom')}
                </platform-button>
            </div>
        </div>`;
    }

    override render() {
        return html`
            ${this.routerPage ? html`
                ${this._connection.value.focused
                    ? html`<a href=${PROVIDER_SETTINGS_PATH}>← ${this.t('router_console.connections')}</a>`
                    : html`<a href="/ai-router">← ${this.t('router_console.back')}</a>`}
                <page-header title=${this.t('settings_page.tab_ai_providers')}></page-header>
            ` : nothing}
            ${this._content()}
        `;
    }

    private _copySettingsLink() {
        const provider = this._connection.value.providerId;
        const path = providerSettingsPath(this._connection.value.task, provider ? 'custom:' + provider : this._connection.value.builtin ?? '');
        this.copyToClipboard(new URL(path, window.location.origin).href, {
            success_i18n_key: 'embed_code_modal.toast_copied',
            error_i18n_key: 'embed_code_modal.err_copy_failed',
        });
    }

    private _settingsLinkButton() {
        const label = this.t('embed_code_modal.copy_page_url');
        return html`<platform-button toolbar density="compact" icon="copy" variant="ghost" aria-label=${label} @click=${this._copySettingsLink}>
            ${label}
        </platform-button>`;
    }

    private async _changeNetwork({ row, mode }: NetworkEdit) {
        const network = this._network;
        if (!network?.providers.includes(row) || this._networkPut.busy || this._feedback?.phase === 'saving') return;
        this._feedback = { row, mode, phase: 'saving' };
        const updated = await this._networkPut.run({ provider: row.provider, expected: row.override, mode });
        // The editor can move between list and detail while the request is in flight.
        if (this._network !== network || !this.isConnected) return;
        if (this._networkPut.error || !updated || updated.provider !== row.provider || updated.override !== mode) {
            this._feedback = { row, mode, phase: 'error' };
            return;
        }
        this._network = { ...network, providers: network.providers.map(item => item === row ? updated : item) };
        this._feedback = { row: updated, mode, phase: 'saved' };
    }

    private _assign(task: string, draft: Record<string, unknown>, ref: string) {
        if (ref === draft.connection_ref) return;
        this._capabilityDrafts = {
            ...this._capabilityDrafts,
            [this._draftKey(task)]: {
                ...draft, connection_ref: ref, base_url: null, folder_id: null, extra_request_headers: null,
            },
        };
    }

    private _connectionChoice(task: string, draft: Record<string, unknown>) {
        const provider = displayText(draft.provider);
        const connections = this._connections.filter(row => row.provider === provider && !(task.startsWith('voice_') && row.base_url));
        const active = displayText(draft.connection_ref);
        return html`<div slot="connection" class="connection-choice">
            <platform-field type="enum" mode="edit" .label=${this.t('settings_page.ai_providers.payment')}
                .value=${active || 'platform'} .config=${{
                    allowBlank: false,
                    values: [
                        { value: 'platform', label: this.t('settings_page.ai_providers.platform_access') },
                        ...connections.map(row => ({ value: row.ref, label: row.label + ' · ' + row.key_masked })),
                    ],
                }} @change=${(event: CustomEvent<{value: string}>) => {
                    const ref = event.detail.value;
                    if (ref === 'platform' || connections.some(row => row.ref === ref)) {
                        this._assign(task, draft, ref === 'platform' ? '' : ref);
                    }
                }}></platform-field>
            <platform-button variant="secondary" data-connect
                @click=${() => this._connect(task, provider)}>
                ${this.t(connections.length ? 'settings_page.ai_providers.manage_keys' : 'settings_page.ai_providers.connect_key')}
            </platform-button>
        </div>`;
    }

    private async _connect(task: string, provider: string) {
        this._returnTo = { task, provider };
        this._selected = provider;
        this.requestUpdate();
        await this.updateComplete;
        this.renderRoot.querySelector('provider-network')?.scrollIntoView({ block: 'nearest' });
    }

    private async _showTask(task: string) {
        this._returnTo = null;
        if (this.routerPage && this._connection.value.task && this._connection.value.task !== task) {
            this.navigate('ai-router-providers', {}, { search: new URL(providerSettingsPath(task), window.location.origin).search });
            return;
        }
        this._expanded = task;
        this.requestUpdate();
        await this.updateComplete;
        const editor = this.renderRoot.querySelector('.task[open] summary, .focused-task .capability-card');
        if (editor instanceof HTMLElement) {
            editor.focus({ preventScroll: true });
            editor.scrollIntoView({ block: 'start' });
        }
    }

    private _resumeTask() {
        const target = this._returnTo;
        if (!target?.label) return;
        const row = this._connections.find(key => key.provider === target.provider && key.label === target.label);
        const draft = this._capabilityDrafts[this._draftKey(target.task)];
        if (row && !(target.task.startsWith('voice_') && row.base_url) && (!draft || draft.provider === row.provider)) {
            const data = this._aiLoad.lastResult;
            const cap = data && Array.isArray(data.capabilities) && data.capabilities.find(
                item => isPlainRecord(item) && item.capability === target.task);
            if (!isPlainRecord(cap)) return;
            this._assign(target.task, draft ?? this._capabilityDraft(cap), row.ref);
            void this._showTask(target.task);
        }
    }

    private _directory(provider: string | null, capabilities: unknown[], customs: unknown[], supported: string[]) {
        const network = this._network;
        if (!network?.providers.length) return nothing;
        const current = network.providers.find(row => row.provider === (provider ?? this._selected))
            ?? (provider ? undefined : network.providers.find(row => this._connections.some(entry => entry.provider === row.provider))
                ?? network.providers[0]);
        if (!current) return nothing;
        const id = current.provider;
        const custom = customs.find(row => isPlainRecord(row) && 'custom:' + row.id === id);
        const tasks = new Map<string, string[]>();
        for (const cap of capabilities) {
            if (isPlainRecord(cap) && typeof cap.connection_ref === 'string' && cap.provider === id) {
                const list = tasks.get(cap.connection_ref) ?? [];
                list.push(displayText(cap.capability));
                tasks.set(cap.connection_ref, list);
            }
        }
        const keys = this._connections.filter(entry => entry.provider === id);
        const connected = new Set(this._connections.map(entry => entry.provider));
        for (const row of customs) if (isPlainRecord(row)) connected.add('custom:' + row.id);
        return html`<provider-network .network=${network} .provider=${provider} .selected=${id}
            .connectedProviders=${connected} .feedback=${this._feedback}
            @provider-select=${(event: CustomEvent<{provider: string}>) => {
                if (id !== event.detail.provider) this._returnTo = null;
                this._selected = event.detail.provider;
            }}
            @network-reload=${() => this._reload()}
            @network-change=${(event: CustomEvent<NetworkEdit>) => this._changeNetwork(event.detail)}>
            ${provider ? nothing : this._addProvider(supported, 'actions')}
            ${custom ? this._providerCard(custom, supported)
                : id.startsWith('custom:') ? nothing : keyed([this._loadedCompany, id].join('/'), html`
                    <company-provider-keys .provider=${id} .company=${this._loadedCompany}
                        .speechOnly=${this._returnTo?.task.startsWith('voice_') ?? false}
                        .connections=${keys} .tasks=${tasks} .balances=${!network.system && !this._balanceLoad.busy ? this._balanceLoad.lastResult?.items ?? [] : []}
                        @show-task=${(event: CustomEvent<{task: string}>) => this._showTask(event.detail.task)}
                        @key-saved=${(event: CustomEvent<{provider: string; label: string}>) => {
                            if (this._returnTo?.provider === event.detail.provider) {
                                this._returnTo.label = event.detail.label;
                                this._resumeTask();
                            }
                        }}></company-provider-keys>`)}
        </provider-network>`;
    }

    private _addProvider(supported: string[], slot = '') {
        const label = this.t('settings_page.ai_providers.add_custom_provider');
        return html`<platform-button toolbar density="compact" slot=${slot} icon="plus" variant="secondary" aria-label=${label}
            @click=${() => this._openCustomProviderModal(supported)}>${label}</platform-button>`;
    }

    private _taskRow(cap: Record<string, unknown>, catalog: Record<string, unknown>) {
        const task = displayText(cap.capability);
        const provider = displayText(cap.provider || cap.platform_default_provider);
        const options = arrayField(catalog[task], 'settings: catalog.' + task);
        const option = options.find(item => isPlainRecord(item) && item.value === provider);
        const title = isPlainRecord(option) ? displayText(option.label) : provider;
        const modelId = displayText(cap.model || (!cap.configured && cap.platform_default_model));
        const choice = isPlainRecord(option) && Array.isArray(option.models)
            ? option.models.find(item => isPlainRecord(item) && item.value === modelId) : null;
        const model = isPlainRecord(choice) ? displayText(choice.label) || modelId : modelId;
        const ownKey = cap.cost_origin === 'company';
        const connection = this._connections.find(entry => entry.ref === cap.connection_ref);
        const badge = taskPaymentBadge(task, provider, modelId, ownKey, this.platformLocale,
            companyQuotes(this._session.value, this._prices.lastResult), key => this.t(key, null, 'billing'));
        const expanded = task === this._expanded;
        const byPlatform = this.t('settings_page.ai_providers.platform_default');
        return html`<details class="task" data-task=${task} .open=${expanded}>
            <summary @click=${(event: Event) => {
                event.preventDefault();
                this._expanded = expanded ? null : task;
                this._returnTo = null;
            }}>
                <span class="name">
                    <platform-icon name=${taskIcons[task] ?? 'layers'} size="16"></platform-icon>
                    ${this.t('settings_page.ai_providers.cap_' + task)}
                </span>
                <span class="choice">
                    <strong>${title || byPlatform}</strong>${model ? html`<span>· ${model}</span>` : nothing}
                </span>
                <span class=${ownKey ? 'payer byok' : badge?.tone === 'success' ? 'payer free' : 'payer'}>
                    ${badge?.label ?? byPlatform}
                    ${connection ? html`<span class="key-name"> · ${connection.label}</span>` : nothing}
                </span>
            </summary>
            ${expanded ? this._renderCapabilityCard(cap, catalog) : nothing}
        </details>`;
    }

    private _content() {
        if (this.routerPage && !this._connection.value.valid) {
            return html`<p role="status">${this.t('router_console.connection_missing')}</p>`;
        }
        if (!this._admin.value) return html`
            <platform-empty-state icon="lock" .hint=${this.t('router_console.provider_admin')}>
                ${this.routerPage ? this._settingsLinkButton() : nothing}
            </platform-empty-state>`;
        if (this._aiLoad.error) return html`
            <p role="alert">${this.t('router_console.provider_error')}</p>
            <platform-button ?disabled=${this._aiLoad.busy} @click=${() => this._reload()}>${this.t('router_limits.refresh')}</platform-button>
        `;
        const data = this._aiLoad.lastResult;
        if (!data || !this._ready) {
            return html`<platform-empty-state loading></platform-empty-state>`;
        }
        if (!isPlainRecord(data)) {
            throw new Error('settings: ai providers payload must be an object');
        }
        const capabilities = arrayField(data.capabilities, 'settings: capabilities');
        const customCapabilities = arrayField(data.custom_capabilities, 'settings: custom capabilities').map(String);
        const customProviders = arrayField(data.custom_providers, 'settings: custom_providers');
        const catalog = recordField(data.catalog, 'settings: catalog');
        const selected = this.routerPage ? this._connection.value.providerId : null;
        const builtin = this.routerPage ? this._connection.value.builtin : null;
        const task = this.routerPage ? this._connection.value.task : null;
        if (builtin !== null) {
            const providers = task && Object.hasOwn(catalog, task) ? catalog[task] : null;
            if (!Array.isArray(providers)
                || !providers.some(item => isPlainRecord(item) && item.value === builtin)) {
                return html`<p role="status">${this.t('router_console.connection_missing')}</p>`;
            }
        }
        if (selected !== null) {
            const provider = customProviders.find(row => isPlainRecord(row) && row.id === selected);
            return html`<section class="focused-task">
                <div class="header">
                    <h3>${this.t('router_console.connection')}</h3>
                    ${provider ? this._settingsLinkButton() : nothing}
                </div>
                ${provider ? this._directory('custom:' + selected, capabilities, customProviders, customCapabilities)
                    : html`<p role="status">${this.t('router_console.connection_missing')}</p>`}
            </section>`;
        }
        if (task !== null) {
            const cap = capabilities.find(row => isPlainRecord(row) && row.capability === task);
            return html`<section class="focused-task">
                ${cap ? html`<div class="header">
                    ${builtin ? html`<a href=${providerSettingsPath(task)}>${this.t('router_console.change_provider')}</a>`
                        : customCapabilities.includes(task) ? this._addProvider(customCapabilities) : nothing}
                    ${this._settingsLinkButton()}
                </div>` : nothing}
                ${cap && (builtin || this._returnTo?.task === task)
                    ? this._directory(builtin ?? this._returnTo?.provider ?? null, capabilities, customProviders, customCapabilities)
                    : nothing}
                ${isPlainRecord(cap) ? this._renderCapabilityCard(cap, catalog)
                    : html`<p role="status">${this.t('router_console.task_missing')}</p>`}
            </section>`;
        }
        return html`
            ${this._directory(null, capabilities, customProviders, customCapabilities)}
            <section>
                <h3>${this.t('settings_page.ai_providers.section_capabilities')}</h3>
                <div class="section-help">${this.t('settings_page.ai_providers.section_capabilities_help')}</div>
                <div class="task-list">
                    ${capabilities.map(cap => {
                        if (!isPlainRecord(cap)) throw new Error('settings: capability must be an object');
                        return this._taskRow(cap, catalog);
                    })}
                </div>
            </section>
            ${this._renderLlmContextCard(data)}
        `;
    }
}

customElements.define('company-ai-providers', CompanyAiProviders);
