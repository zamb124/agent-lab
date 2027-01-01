/**
 * Страница настроек — настройки компании.
 *
 * Состав:
 *   - Профиль компании (имя, monthly_budget, metadata JSON).
 *   - AI providers (capabilities + custom OpenAI-compatible providers) — общий <company-ai-providers> с Router.
 *   - Platform LLM model scoring — только active company system.
 *
 * Все взаимодействие с AI-настройками — через resource-операции
 * apps/frontend/ui/events/resources/settings.resource.js.
 */
import '@platform/lib/components/platform-price-chip.js';
import { formatPlatformDateTime } from '@platform/lib/utils/format-platform-date.js';
import { html, css, nothing } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import { formatDurationSeconds } from '@platform/lib/utils/format-duration.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-empty-state.js';
import '@platform/lib/components/platform-button.js';
import type { LLMModelScoreItem as RankedModel } from '@platform/lib/events/wire/frontend.gen.js';
import { modelRankingStyles } from './model-ranking.styles.js';
import '@platform/lib/components/fields/platform-field.js';
import '../../components/company-storage-settings.js';
import '../../components/provider-balances.js';
import '../../components/company-ai-providers.js';
import { displayText } from '../../_helpers/settings-values.js';
const SEARCH_PROVIDER_CATALOG = Object.freeze({
    tinyfish: { label: 'TinyFish', logo: 'TF', tone: 'cyan', docs_url: 'https://app.tinyfish.ai' },
    linkup: { label: 'Linkup', logo: 'LU', tone: 'green', docs_url: 'https://app.linkup.so' },
    serper: { label: 'Serper', logo: 'G', tone: 'blue', docs_url: 'https://serper.dev' },
    tavily: { label: 'Tavily', logo: 'TV', tone: 'violet', docs_url: 'https://tavily.com' },
});
import '@platform/lib/components/platform-help-hint.js';
import {
    LlmProviderStatusStrip,
    llmProviderErrorClassIsBlocking,
    llmProviderErrorClassLabel,
} from '../../components/llm-provider-status-strip.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';
import type { OpController } from '@platform/lib/base/use-resource.js';
import { isPlainRecord, recordField } from '@platform/lib/events/payload.js';

function companyIdOf(company: unknown): string | null {
    if (!isPlainRecord(company) || typeof company.company_id !== 'string') return null;
    return company.company_id;
}

function canViewBalances(company: unknown): boolean {
    return isPlainRecord(company) && company.can_view_provider_balances === true;
}

function searchProviderMeta(providerId: unknown): { label: string; logo: string; tone: string; docs_url: string } {
    switch (providerId) {
        case 'tinyfish':
            return SEARCH_PROVIDER_CATALOG.tinyfish;
        case 'linkup':
            return SEARCH_PROVIDER_CATALOG.linkup;
        case 'serper':
            return SEARCH_PROVIDER_CATALOG.serper;
        case 'tavily':
            return SEARCH_PROVIDER_CATALOG.tavily;
        default:
            throw new Error(`settings-page: unknown search provider ${String(providerId)}`);
    }
}

interface SearchProviderDraft {
    provider_id: string;
    enabled: boolean;
    credential_source: 'company' | 'platform';
    api_key: string;
    base_url: string;
    timeout_seconds: number | null;
    depth: string;
    search_depth: string;
    topic: string;
    include_answer: boolean | null;
}

interface ModelScoreDraft {
    capability: string;
    provider: string;
    model_id: string;
    editorial_prior: number;
    enabled: boolean;
    note: string;
}

function emptyModelScore(): ModelScoreDraft {
    return { capability: 'llm_chat', provider: '', model_id: '', editorial_prior: 0, enabled: true, note: '' };
}

function requireSearchProviderId(provider: Record<string, unknown>): string {
    if (typeof provider.provider_id !== 'string' || provider.provider_id.length === 0) {
        throw new Error('settings: search provider_id required');
    }
    return provider.provider_id;
}

function scoreField(row: Record<string, unknown>, field: string): string {
    const value = row[field];
    if (typeof value !== 'string') {
        throw new Error(`model scoring: ${field} must be a string`);
    }
    return value;
}

function searchProviderDraftFrom(provider: Record<string, unknown>): SearchProviderDraft {
    return {
        provider_id: requireSearchProviderId(provider),
        enabled: provider.enabled === true,
        credential_source: provider.credential_source === 'company' ? 'company' : 'platform',
        api_key: '',
        base_url: typeof provider.base_url === 'string' ? provider.base_url : '',
        timeout_seconds: typeof provider.timeout_seconds === 'number' ? provider.timeout_seconds : null,
        depth: typeof provider.depth === 'string' ? provider.depth : '',
        search_depth: typeof provider.search_depth === 'string' ? provider.search_depth : '',
        topic: typeof provider.topic === 'string' ? provider.topic : '',
        include_answer: typeof provider.include_answer === 'boolean' ? provider.include_answer : null,
    };
}

function budgetNumber(value: unknown): number {
    if (value === undefined || value === null || value === '') return 0;
    const parsed = typeof value === 'number' ? value : typeof value === 'string' ? Number(value) : Number.NaN;
    if (!Number.isFinite(parsed)) throw new Error('settings: monthly_budget must be a number');
    return parsed;
}

const INTEGRATION_LIST = Object.freeze([
    { id: 'networkle', route: '/networkle' },
    { id: 'flows', route: '/flows' },
    { id: 'rag', route: '/rag' },
    { id: 'sync', route: '/sync' },
]);

export class FrontendSettingsPage extends PlatformPage {
    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        modelRankingStyles,
        css`
            :host { display: block; container-type: inline-size; }

            .settings-sections { display: none; }
            @container (max-width: 1100px) {
                platform-field.settings-sections { display: block; margin-bottom: var(--space-3); }
                .tabs[role=group] { display: none; }
            }
            .tabs {
                display: flex;
                gap: var(--space-1);
                margin-bottom: var(--space-3);
                border-bottom: 1px solid var(--glass-border-subtle);
                overflow-x: auto;
            }
            .tab {
                flex-shrink: 0;
                white-space: nowrap;
                padding: var(--space-2) var(--space-3);
                background: transparent;
                color: var(--text-secondary);
                border: none;
                cursor: pointer;
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
                border-bottom: 2px solid transparent;
            }
            .tab[data-active="true"] {
                color: var(--text-primary);
                border-bottom-color: var(--accent);
            }

            section { margin-bottom: var(--space-4); }
            section > h3 {
                color: var(--text-primary);
                font-size: var(--text-sm);
                font-weight: var(--font-semibold);
                margin: 0 0 var(--space-2) 0;
            }
            section > .header {
                display: flex; align-items: center; justify-content: space-between;
                gap: var(--space-3);
                margin-bottom: var(--space-2);
            }
            section > .header h3 {
                margin: 0;
                color: var(--text-primary);
                font-size: var(--text-sm);
                font-weight: var(--font-semibold);
            }
            section .section-help {
                color: var(--text-tertiary);
                font-size: var(--text-xs);
                margin-bottom: var(--space-2);
            }

            .form { display: flex; flex-direction: column; gap: var(--space-2); width: 100%; min-width: 0; }
            .form-narrow { max-width: 560px; }
            .field-error { color: var(--error); font-size: var(--text-xs); }

            .info-grid {
                display: grid;
                grid-template-columns: 140px 1fr;
                gap: var(--space-1) var(--space-2);
                font-size: var(--text-xs);
                background: var(--glass-solid-subtle);
                padding: var(--space-2) var(--space-3);
                border-radius: var(--radius-md);
            }
            .info-grid dt { color: var(--text-tertiary); }
            .info-grid dd { margin: 0; color: var(--text-primary); font-family: var(--font-mono); font-size: var(--text-xs); }


            /* === Двухколоночные сетки на широких экранах === */
            .two-col {
                display: grid;
                grid-template-columns: 1fr;
                gap: var(--space-3);
            }
            .three-col {
                display: grid;
                grid-template-columns: 1fr;
                gap: var(--space-2);
            }
            @container (min-width: 880px) {
                .two-col { grid-template-columns: repeat(2, minmax(0, 1fr)); }
            }
            @container (min-width: 1320px) {
                .two-col { grid-template-columns: repeat(3, minmax(0, 1fr)); }
            }

            .integration-grid {
                display: grid;
                grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
                gap: var(--space-2);
            }
            .integration-card {
                padding: var(--space-3);
                background: var(--glass-solid-subtle);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-lg);
                display: flex; flex-direction: column; gap: var(--space-1);
            }
            .integration-card .integration-name { color: var(--text-primary); font-weight: var(--font-semibold); font-size: var(--text-sm); }
            .integration-card .integration-id { color: var(--text-tertiary); font-size: var(--text-xs); font-family: var(--font-mono); }

            .empty {
                padding: var(--space-3);
                text-align: center; color: var(--text-tertiary);
                background: var(--glass-solid-subtle);
                border: 1px dashed var(--glass-border-subtle);
                border-radius: var(--radius-md);
                font-size: var(--text-xs);
            }

            .search-provider-hero {
                display: grid;
                grid-template-columns: 1fr;
                gap: var(--space-3);
                padding: var(--space-4);
                margin-bottom: var(--space-3);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-md);
                background:
                    linear-gradient(135deg, color-mix(in srgb, var(--accent) 16%, transparent), transparent 52%),
                    var(--glass-solid-subtle);
            }
            @container (min-width: 880px) {
                .search-provider-hero { grid-template-columns: minmax(0, 1.4fr) minmax(260px, 0.6fr); }
            }
            .search-provider-hero h3 {
                margin: 0 0 var(--space-1);
                color: var(--text-primary);
                font-size: var(--text-lg);
                font-weight: var(--font-semibold);
            }
            .search-provider-hero p {
                margin: 0;
                color: var(--text-secondary);
                font-size: var(--text-sm);
                line-height: 1.55;
            }
            .billing-note {
                display: grid;
                gap: var(--space-1);
                align-self: start;
                padding: var(--space-3);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-md);
                background: color-mix(in srgb, var(--glass-solid-subtle) 80%, transparent);
                color: var(--text-secondary);
                font-size: var(--text-xs);
            }
            .billing-note strong { color: var(--text-primary); font-size: var(--text-sm); }

            .search-provider-grid {
                display: grid;
                grid-template-columns: 1fr;
                gap: var(--space-3);
            }
            @container (min-width: 1040px) {
                .search-provider-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
            }
            .search-provider-card {
                min-width: 0;
                padding: var(--space-3);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-lg);
                background: var(--glass-solid-subtle);
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
            }
            .search-provider-card[data-source="company"] {
                border-color: color-mix(in srgb, var(--accent) 42%, var(--glass-border-subtle));
                box-shadow: 0 0 0 1px color-mix(in srgb, var(--accent) 14%, transparent);
            }
            .provider-card-head {
                display: grid;
                grid-template-columns: auto minmax(0, 1fr) auto;
                gap: var(--space-2);
                align-items: start;
            }
            .provider-logo {
                width: 44px;
                height: 44px;
                border-radius: var(--radius-md);
                display: grid;
                place-items: center;
                font-weight: var(--font-semibold);
                color: var(--text-on-accent);
                letter-spacing: 0;
                box-shadow: inset 0 0 0 1px var(--glass-tint-strong);
            }
            .provider-logo[data-tone="cyan"] { background: linear-gradient(135deg, var(--info), var(--success)); }
            .provider-logo[data-tone="green"] { background: linear-gradient(135deg, var(--success), var(--accent)); }
            .provider-logo[data-tone="blue"] { background: linear-gradient(135deg, var(--accent), var(--info)); }
            .provider-logo[data-tone="violet"] { background: linear-gradient(135deg, var(--accent), var(--accent-tertiary)); }
            .provider-title {
                min-width: 0;
                display: flex;
                flex-direction: column;
                gap: var(--space-1);
            }
            .provider-title-row {
                display: flex;
                align-items: center;
                gap: var(--space-1);
                min-width: 0;
            }
            .provider-title-row h4 {
                margin: 0;
                color: var(--text-primary);
                font-size: var(--text-sm);
                font-weight: var(--font-semibold);
            }
            .provider-description {
                color: var(--text-tertiary);
                font-size: var(--text-xs);
                line-height: 1.45;
            }
            .info-dot {
                width: 22px;
                height: 22px;
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-full);
                background: transparent;
                color: var(--text-tertiary);
                cursor: help;
                font-size: var(--text-xs);
                display: inline-flex;
                align-items: center;
                justify-content: center;
            }
            .provider-status {
                display: flex;
                gap: var(--space-1);
                flex-wrap: wrap;
                justify-content: flex-end;
            }
            .provider-pill {
                display: inline-flex;
                align-items: center;
                gap: 6px;
                padding: 5px 9px;
                border-radius: var(--radius-full);
                background: color-mix(in srgb, var(--glass-solid-subtle) 78%, transparent);
                color: var(--text-secondary);
                font-size: var(--text-xs);
                font-weight: var(--font-medium);
                border: 1px solid var(--glass-border-subtle);
            }
            .provider-pill[data-ok="true"]::before {
                content: "";
                width: 7px;
                height: 7px;
                border-radius: var(--radius-full);
                background: var(--success);
            }
            .provider-form {
                display: grid;
                grid-template-columns: 1fr;
                gap: var(--space-2);
            }
            @container (min-width: 720px) {
                .provider-form.two { grid-template-columns: repeat(2, minmax(0, 1fr)); }
            }
            .credential-switch {
                display: inline-flex;
                padding: 4px;
                border-radius: var(--radius-full);
                border: 1px solid var(--glass-border-subtle);
                background: color-mix(in srgb, var(--glass-solid-subtle) 80%, transparent);
                gap: 4px;
                width: fit-content;
            }
            .credential-switch button {
                border: 0;
                border-radius: var(--radius-full);
                padding: 7px 11px;
                background: transparent;
                color: var(--text-secondary);
                font-size: var(--text-xs);
                font-weight: var(--font-semibold);
                cursor: pointer;
            }
            .credential-switch button[data-active="true"] {
                background: var(--accent);
                color: var(--text-on-accent);
            }
            .provider-actions {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
                flex-wrap: wrap;
                padding-top: var(--space-1);
                border-top: 1px solid var(--glass-border-subtle);
            }
            .order-controls {
                display: inline-flex;
                flex-wrap: wrap;
                gap: var(--space-1);
            }

        `,
    ];

    static override properties: PropertyDeclarations = {
        _activeTab: { state: true },
        _storageName: { state: true },
        _storageEndpoint: { state: true },
        _storageBucket: { state: true },
        _storageRegion: { state: true },
        _storageAccessKey: { state: true },
        _storageSecret: { state: true },
        _storageKind: { state: true },
        _storageTargetId: { state: true },
        _name: { state: true },
        _monthlyBudget: { state: true },
        _metadataJson: { state: true },
        _metadataError: { state: true },
        _searchProviderDrafts: { state: true },
        _searchProviderOrder: { state: true },
        _modelScoreDrafts: { state: true },
        _modelScoreNew: { state: true },
        _scoreStatusFilter: { state: true },
        _rankQuery: { state: true },
        _rankingKey: { state: true },
        _resetPending: { state: true },
    }
    declare _activeTab: string;
    declare _storageName: string;
    declare _storageEndpoint: string;
    declare _storageBucket: string;
    declare _storageRegion: string;
    declare _storageAccessKey: string;
    declare _storageSecret: string;
    declare _storageKind: string;
    declare _storageTargetId: string;
    declare _name: string;
    declare _monthlyBudget: number;
    declare _metadataJson: string;
    declare _metadataError: string;
    declare _searchProviderDrafts: Record<string, SearchProviderDraft>;
    declare _searchProviderOrder: string[];
    declare _modelScoreDrafts: Record<string, ModelScoreDraft>;
    declare _modelScoreNew: ModelScoreDraft;
    declare _scoreStatusFilter: string;
    declare _rankQuery: string;
    declare _rankingKey: string;
    declare _resetPending: boolean;

    constructor() {
        super();
        this._load = this.useOp('frontend/settings_load');
        this._update = this.useOp('frontend/settings_update');
        this._searchLoad = this.useOp('search/providers_load');
        this._searchProviderPut = this.useOp('search/provider_update');
        this._searchProviderOrderPut = this.useOp('search/provider_order_update');
        this._searchProviderDelete = this.useOp('search/provider_reset');
        this._scoreUpsert = this.useOp('frontend/llm_model_score_upsert');
        this._scoreDelete = this.useOp('frontend/llm_model_score_delete');
        this._scoreProbe = this.useOp('frontend/llm_model_scores_probe_providers');
        this._loaded = false;
        this._searchLoaded = false;
        this._scoresLoaded = false;
        this._lastSeededCompanyRef = null;
        this._lastSeededSearchRef = null;
        this._activeTab = 'company';
        this._storageName = '';
        this._storageEndpoint = '';
        this._storageBucket = '';
        this._storageRegion = 'us-east-1';
        this._storageAccessKey = '';
        this._storageSecret = '';
        this._storageKind = '';
        this._storageTargetId = 'platform';
        this._name = '';
        this._monthlyBudget = 0;
        this._metadataJson = '{}';
        this._metadataError = '';
        this._searchProviderDrafts = {};
        this._searchProviderOrder = [];
        this._modelScoreDrafts = {};
        this._scoreStatusFilter = 'all';
        this._rankQuery = '';
        this._rankingKey = '';
        this._resetPending = false;
        this._modelScoreNew = emptyModelScore();
    }
    private _load: OpController;
    private _update: OpController;
    private _searchLoad: OpController;
    private _searchProviderPut: OpController;
    private _searchProviderOrderPut: OpController;
    private _searchProviderDelete: OpController;
    private readonly _scoreLoad = this.useOp('frontend/llm_model_scores_load');
    private _scoreUpsert: OpController;
    private _scoreDelete: OpController;
    private readonly _scoreRefreshCache = this.useOp('frontend/llm_model_scores_refresh_cache');
    private _scoreProbe: OpController;
    private _loaded: boolean;
    private _searchLoaded: boolean;
    private _scoresLoaded: boolean;
    private _lastSeededCompanyRef: unknown;
    private _lastSeededSearchRef: unknown;


    override willUpdate(changed: PropertyValues<this>) {
        super.willUpdate(changed);
        if (!this._loaded) {
            this._loaded = true;
            this._load.run();
        }
        if (this._activeTab === 'search_providers' && !this._searchLoaded) {
            this._searchLoaded = true;
            this._searchLoad.run();
        }
        const company = this._load.lastResult;
        const companyId = companyIdOf(company);
        if (companyId === 'system' && this._activeTab === 'model_scoring' && !this._scoresLoaded) {
            this._scoresLoaded = true;
            this._scoreLoad.run();
        }
        if (companyId !== null && ((companyId !== 'system' && this._activeTab === 'model_scoring')
            || (!canViewBalances(company) && this._activeTab === 'provider_balances'))) {
            this._activeTab = 'company';
        }
        if (isPlainRecord(company) && company !== this._lastSeededCompanyRef) {
            this._lastSeededCompanyRef = company;
            this._seedDraft(company);
        }
        const search = this._searchLoad.lastResult;
        if (isPlainRecord(search) && search !== this._lastSeededSearchRef) {
            this._lastSeededSearchRef = search;
            this._seedSearchDraft(search);
        }
    }

    _seedDraft(company: Record<string, unknown>) {
        this._name = displayText(company.name);
        this._monthlyBudget = budgetNumber(company.monthly_budget);
        const metadata = recordField(company.metadata, 'settings: company.metadata');
        this._metadataJson = JSON.stringify(metadata, null, 2);
    }

    _seedSearchDraft(data: Record<string, unknown>) {
        const providers = Array.isArray(data.providers) ? data.providers : [];
        const drafts: Record<string, SearchProviderDraft> = {};
        for (const provider of providers) {
            if (!isPlainRecord(provider) || typeof provider.provider_id !== 'string') {
                continue;
            }
            drafts[provider.provider_id] = searchProviderDraftFrom(provider);
        }
        this._searchProviderDrafts = drafts;
        const order: string[] = [];
        if (Array.isArray(data.provider_order)) {
            for (const providerId of data.provider_order) {
                if (typeof providerId !== 'string' || providerId.length === 0) {
                    throw new Error('settings: provider_order id must be a string');
                }
                order.push(providerId);
            }
        }
        this._searchProviderOrder = order;
    }

    _setTab(tab: string) {
        this._activeTab = tab;
    }

    _save() {
        let metadata = null;
        const trimmed = this._metadataJson.trim();
        if (trimmed) {
            try {
                const parsed = JSON.parse(trimmed);
                if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
                    metadata = parsed;
                    this._metadataError = '';
                } else {
                    this._metadataError = this.t('settings_page.metadata_invalid');
                    return;
                }
            } catch (err) {
                if (!(err instanceof SyntaxError)) throw err;
                this._metadataError = this.t('settings_page.metadata_invalid');
                return;
            }
        }
        const body: Record<string, unknown> = {
            name: this._name.trim(),
            monthly_budget: this._monthlyBudget,
        };
        if (metadata !== null) body.metadata = metadata;
        this._update.run(body);
    }

    _renderTabs() {
        const isSystem = companyIdOf(this._load.lastResult) === 'system';
        const tabs = [
            { id: 'company', label: this.t('settings_page.tab_company') },
            { id: 'ai_providers', label: this.t('settings_page.tab_ai_providers') },
            { id: 'search_providers', label: this.t('settings_page.tab_search_providers') },
            ...(canViewBalances(this._load.lastResult) ? [
                { id: 'provider_balances', label: this.t('settings_page.balances.title') },
            ] : []),
            ...(isSystem ? [{ id: 'model_scoring', label: this.t('settings_page.tab_model_scoring') }] : []),
            { id: 'security', label: this.t('settings_page.tab_security') },
            { id: 'integrations', label: this.t('settings_page.tab_integrations') },
            { id: 'storages', label: this.t('settings_page.tab_storages') },
        ];
        return html`
            <platform-field type="enum" mode="edit" class="settings-sections"
                aria-label=${this.t('settings_page.title')} .value=${this._activeTab}
                .config=${{ allowBlank: false, values: tabs.map(({id, label}) => ({ value: id, label })) }}
                @change=${(event: CustomEvent<{value: string}>) => {
                    const section = tabs.find(tab => tab.id === event.detail.value);
                    if (section) this._setTab(section.id);
                }}>
            </platform-field>
            <div class="tabs" role="group" aria-label=${this.t('settings_page.title')}>
                ${tabs.map((t) => html`
                    <button class="tab" aria-pressed=${String(this._activeTab === t.id)}
                        data-active=${this._activeTab === t.id ? 'true' : 'false'}
                        @click=${() => this._setTab(t.id)}
                    >${t.label}</button>
                `)}
            </div>
        `;
    }

    _renderStoragesTab() {
        return html`<company-storage-settings></company-storage-settings>`;
    }

    _renderCompanyTab(company: Record<string, unknown>) {
        const saving = this._update.busy;
        return html`
            <div class="two-col">
                <section>
                    <h3>${this.t('settings_page.section_company')}</h3>
                    <div class="info-grid">
                        <dt>${this.t('settings_page.company_id')}</dt><dd>${displayText(company.company_id)}</dd>
                        <dt>${this.t('settings_page.company_status')}</dt><dd>${displayText(company.status)}</dd>
                        <dt>${this.t('settings_page.company_owner')}</dt><dd>${company.owner_user_id ? html`<platform-user-chip user-id=${company.owner_user_id} density="compact"></platform-user-chip>` : ''}</dd>
                        <dt>${this.t('settings_page.tariff_plan')}</dt><dd>${displayText(company.tariff_plan)}</dd>
                        <dt>${this.t('settings_page.created_at')}</dt><dd>${typeof company.created_at === 'string' && company.created_at.length > 0 ? formatPlatformDateTime(company.created_at, this.platformLocale) : ''}</dd>
                    </div>
                </section>

                <section>
                    <h3>${this.t('settings_page.company_section')}</h3>
                    <div class="form form-narrow">
                        <platform-field
                            type="string"
                            mode="edit"
                            label=${this.t('settings_page.label_company_name')}
                            .value=${this._name}
                            @change=${(e: CustomEvent) => {
                                if (!e.detail || typeof e.detail.value !== 'string') {
                                    throw new Error('settings: company name expects detail.value string');
                                }
                                this._name = e.detail.value;
                            }}
                        ></platform-field>
                        <platform-field
                            type="string"
                            mode="view"
                            label=${this.t('settings_page.label_subdomain')}
                            .value=${displayText(company.subdomain)}
                        ></platform-field>
                        <platform-field
                            type="integer"
                            mode="edit"
                            label=${this.t('settings_page.label_monthly_budget')}
                            .value=${this._monthlyBudget}
                            @change=${(e: CustomEvent) => {
                                if (!e.detail || e.detail.value === null || typeof e.detail.value !== 'number') {
                                    throw new Error('settings: monthly budget expects integer detail.value');
                                }
                                this._monthlyBudget = e.detail.value;
                            }}
                        ></platform-field>
                        <small class="section-help">${this.t('settings_page.budget_help')}</small>
                    </div>
                </section>
            </div>

            <section>
                <h3>${this.t('settings_page.metadata_title')}</h3>
                <div class="section-help">${this.t('settings_page.metadata_help')}</div>
                <div class="form">
                    <platform-field
                        type="text"
                        mode="edit"
                        label=""
                        .value=${this._metadataJson}
                        @change=${(e: CustomEvent) => {
                            if (!e.detail || typeof e.detail.value !== 'string') {
                                throw new Error('settings: metadata expects detail.value string');
                            }
                            this._metadataJson = e.detail.value;
                            this._metadataError = '';
                        }}
                    ></platform-field>
                    ${this._metadataError ? html`<div class="field-error">${this._metadataError}</div>` : ''}
                </div>
            </section>

            <button class="btn btn-primary" ?disabled=${saving} @click=${this._save}>
                ${saving ? this.t('settings_page.saving') : this.t('settings_page.save')}
            </button>
        `;
    }

    _searchProviderDraft(provider: Record<string, unknown>): SearchProviderDraft {
        const providerId = requireSearchProviderId(provider);
        const draft = this._searchProviderDrafts[providerId];
        if (draft !== undefined) {
            return draft;
        }
        return searchProviderDraftFrom(provider);
    }

    _setSearchProviderDraft(providerId: string, patch: Partial<SearchProviderDraft>) {
        const current = this._searchProviderDrafts[providerId];
        if (current === undefined) {
            throw new Error(`search provider draft missing: ${providerId}`);
        }
        this._searchProviderDrafts = {
            ...this._searchProviderDrafts,
            [providerId]: {
                ...current,
                ...patch,
            },
        };
    }

    _saveSearchProvider(providerId: string) {
        const draft = this._searchProviderDrafts[providerId];
        if (draft === undefined) {
            return;
        }
        const body: Record<string, unknown> = {
            provider_id: providerId,
            enabled: draft.enabled === true,
            credential_source: draft.credential_source === 'company' ? 'company' : 'platform',
            base_url: draft.base_url ? String(draft.base_url) : null,
            timeout_seconds: typeof draft.timeout_seconds === 'number' ? draft.timeout_seconds : null,
            depth: draft.depth ? String(draft.depth) : null,
            search_depth: draft.search_depth ? String(draft.search_depth) : null,
            topic: draft.topic ? String(draft.topic) : null,
            include_answer: typeof draft.include_answer === 'boolean' ? draft.include_answer : null,
        };
        if (draft.credential_source === 'company' && draft.api_key && String(draft.api_key).trim()) {
            body.api_key = String(draft.api_key).trim();
        }
        this._searchProviderPut.run(body);
    }

    _resetSearchProvider(providerId: string) {
        this._searchProviderDelete.run({ provider_id: providerId });
    }

    _moveSearchProvider(providerId: string, delta: number) {
        const current = this._searchProviderOrder.slice();
        const index = current.indexOf(providerId);
        if (index < 0) {
            return;
        }
        const target = index + delta;
        if (target < 0 || target >= current.length) {
            return;
        }
        const next = current.slice();
        const item = next[index];
        if (item === undefined) {
            throw new Error('settings: search provider order entry missing');
        }
        next.splice(index, 1);
        next.splice(target, 0, item);
        this._searchProviderOrder = next;
        this._searchProviderOrderPut.run({ provider_order: next });
    }

    _renderSearchProviderSpecificFields(provider: Record<string, unknown>, draft: SearchProviderDraft) {
        const providerId = requireSearchProviderId(provider);
        if (providerId === 'linkup') {
            return html`
                <platform-field
                    type="enum"
                    mode="edit"
                    label=${this.t('settings_page.search_providers.depth')}
                    .value=${draft.depth}
                    .config=${{ values: [
                        { value: '', label: this.t('settings_page.search_providers.platform_default') },
                        { value: 'fast', label: 'fast' },
                        { value: 'standard', label: 'standard' },
                        { value: 'deep', label: 'deep' },
                    ] }}
                    @change=${(e: CustomEvent) => {
                        if (!e.detail || typeof e.detail.value !== 'string') {
                            throw new Error('search provider depth expects string detail.value');
                        }
                        this._setSearchProviderDraft(providerId, { depth: e.detail.value });
                    }}
                ></platform-field>
            `;
        }
        if (providerId === 'tavily') {
            return html`
                <platform-field
                    type="enum"
                    mode="edit"
                    label=${this.t('settings_page.search_providers.search_depth')}
                    .value=${draft.search_depth}
                    .config=${{ values: [
                        { value: '', label: this.t('settings_page.search_providers.platform_default') },
                        { value: 'basic', label: 'basic' },
                        { value: 'advanced', label: 'advanced' },
                    ] }}
                    @change=${(e: CustomEvent) => {
                        if (!e.detail || typeof e.detail.value !== 'string') {
                            throw new Error('search provider search_depth expects string detail.value');
                        }
                        this._setSearchProviderDraft(providerId, { search_depth: e.detail.value });
                    }}
                ></platform-field>
                <platform-field
                    type="enum"
                    mode="edit"
                    label=${this.t('settings_page.search_providers.topic')}
                    .value=${draft.topic}
                    .config=${{ values: [
                        { value: '', label: this.t('settings_page.search_providers.platform_default') },
                        { value: 'general', label: 'general' },
                        { value: 'news', label: 'news' },
                        { value: 'finance', label: 'finance' },
                    ] }}
                    @change=${(e: CustomEvent) => {
                        if (!e.detail || typeof e.detail.value !== 'string') {
                            throw new Error('search provider topic expects string detail.value');
                        }
                        this._setSearchProviderDraft(providerId, { topic: e.detail.value });
                    }}
                ></platform-field>
                <platform-field
                    type="boolean"
                    mode="edit"
                    label=${this.t('settings_page.search_providers.include_answer')}
                    .value=${draft.include_answer === true}
                    @change=${(e: CustomEvent) => {
                        if (!e.detail || typeof e.detail.value !== 'boolean') {
                            throw new Error('search provider include_answer expects boolean detail.value');
                        }
                        this._setSearchProviderDraft(providerId, { include_answer: e.detail.value });
                    }}
                ></platform-field>
            `;
        }
        return '';
    }

    _renderSearchProviderCard(provider: Record<string, unknown>) {
        const providerId = requireSearchProviderId(provider);
        const draft = this._searchProviderDraft(provider);
        const meta = searchProviderMeta(providerId);
        const { label, logo, tone } = meta;
        const description = this.t(`settings_page.search_providers.catalog.${providerId}.description`);
        const tooltip = this.t(`settings_page.search_providers.catalog.${providerId}.tooltip`);
        const isCompany = draft.credential_source === 'company';
        return html`
            <article class="search-provider-card" data-source=${isCompany ? 'company' : 'platform'}>
                <div class="provider-card-head">
                    <div class="provider-logo" data-tone=${tone}>${logo}</div>
                    <div class="provider-title">
                        <div class="provider-title-row">
                            <h4>${label}</h4>
                            <platform-price-chip .action=${providerId} .provider=${providerId} .external=${isCompany}></platform-price-chip>
                            <button class="info-dot" type="button" title=${tooltip} aria-label=${tooltip}>?</button>
                        </div>
                        <div class="provider-description">${description}</div>
                    </div>
                    <div class="provider-status">
                        <span class="provider-pill" data-ok=${provider.platform_enabled === true ? 'true' : 'false'}>
                            ${provider.platform_key_configured === true
                                ? this.t('settings_page.search_providers.platform_key_ready')
                                : this.t('settings_page.search_providers.platform_key_missing')}
                        </span>
                        ${provider.key_masked
                            ? html`<span class="provider-pill" data-ok="true">${provider.key_masked}</span>`
                            : ''}
                    </div>
                </div>

                <div class="credential-switch" role="group" aria-label=${this.t('settings_page.search_providers.credential_source')}>
                    <button
                        type="button"
                        data-active=${isCompany ? 'false' : 'true'}
                        @click=${() => this._setSearchProviderDraft(providerId, { credential_source: 'platform' })}
                    >${this.t('settings_page.search_providers.source_platform')}</button>
                    <button
                        type="button"
                        data-active=${isCompany ? 'true' : 'false'}
                        @click=${() => this._setSearchProviderDraft(providerId, { credential_source: 'company' })}
                    >${this.t('settings_page.search_providers.source_company')}</button>
                </div>

                <div class="provider-form two">
                    <platform-field
                        type="boolean"
                        mode="edit"
                        label=${this.t('settings_page.search_providers.enabled')}
                        .value=${draft.enabled === true}
                        @change=${(e: CustomEvent) => {
                            if (!e.detail || typeof e.detail.value !== 'boolean') {
                                throw new Error('search provider enabled expects boolean detail.value');
                            }
                            this._setSearchProviderDraft(providerId, { enabled: e.detail.value });
                        }}
                    ></platform-field>
                    <platform-field
                        type="number"
                        mode="edit"
                        label=${this.t('settings_page.search_providers.timeout')}
                        .value=${draft.timeout_seconds}
                        placeholder=${this.t('settings_page.search_providers.platform_default')}
                        @change=${(e: CustomEvent) => {
                            if (!e.detail || (e.detail.value !== null && typeof e.detail.value !== 'number')) {
                                throw new Error('search provider timeout expects numeric detail.value');
                            }
                            this._setSearchProviderDraft(providerId, { timeout_seconds: e.detail.value });
                        }}
                    ></platform-field>
                    <platform-field
                        type="string"
                        mode="edit"
                        label=${this.t('settings_page.search_providers.base_url')}
                        .value=${draft.base_url}
                        placeholder=${provider.platform_base_url}
                        @change=${(e: CustomEvent) => {
                            if (!e.detail || typeof e.detail.value !== 'string') {
                                throw new Error('search provider base_url expects string detail.value');
                            }
                            this._setSearchProviderDraft(providerId, { base_url: e.detail.value });
                        }}
                    ></platform-field>
                    ${isCompany
                        ? html`
                            <platform-field
                                type="string"
                                mode="edit"
                                input-type="password"
                                label=${this.t('settings_page.search_providers.api_key')}
                                .value=${draft.api_key}
                                placeholder=${provider.key_masked
                                    ? this.t('settings_page.search_providers.keep_existing_key')
                                    : 'sk-...'}
                                @change=${(e: CustomEvent) => {
                                    if (!e.detail || typeof e.detail.value !== 'string') {
                                        throw new Error('search provider api_key expects string detail.value');
                                    }
                                    this._setSearchProviderDraft(providerId, { api_key: e.detail.value });
                                }}
                            ></platform-field>
                        `
                        : ''}
                    ${this._renderSearchProviderSpecificFields(provider, draft)}
                </div>

                <div class="provider-actions">
                    <div class="order-controls">
                        <platform-button
                            variant="ghost"
                            @click=${() => this._moveSearchProvider(providerId, -1)}
                        >${this.t('settings_page.search_providers.move_up')}</platform-button>
                        <platform-button
                            variant="ghost"
                            @click=${() => this._moveSearchProvider(providerId, 1)}
                        >${this.t('settings_page.search_providers.move_down')}</platform-button>
                    </div>
                    <div class="order-controls">
                        <platform-button
                            variant="ghost"
                            ?disabled=${this._searchProviderDelete.busy}
                            @click=${() => this._resetSearchProvider(providerId)}
                        >${this.t('settings_page.search_providers.reset')}</platform-button>
                        <platform-button
                            ?disabled=${this._searchProviderPut.busy}
                            @click=${() => this._saveSearchProvider(providerId)}
                        >${this.t('settings_page.search_providers.save')}</platform-button>
                    </div>
                </div>
            </article>
        `;
    }

    _renderSearchProvidersTab() {
        const data = this._searchLoad.lastResult;
        if (!data) {
            return html`<platform-empty-state loading></platform-empty-state>`;
        }
        const providers = isPlainRecord(data) && Array.isArray(data.providers) ? data.providers : [];
        const providerRecords = providers.filter((provider): provider is Record<string, unknown> => isPlainRecord(provider) && typeof provider.provider_id === 'string');
        const order = this._searchProviderOrder;
        const orderedProviders: Record<string, unknown>[] = [];
        for (const providerId of order) {
            const provider = providerRecords.find((item) => item.provider_id === providerId);
            if (provider !== undefined) {
                orderedProviders.push(provider);
            }
        }
        for (const provider of providerRecords) {
            if (!order.includes(requireSearchProviderId(provider))) {
                orderedProviders.push(provider);
            }
        }
        return html`
            <section class="search-provider-hero">
                <div>
                    <h3>${this.t('settings_page.search_providers.title')}</h3>
                    <p>${this.t('settings_page.search_providers.subtitle')}</p>
                </div>
                <div class="billing-note">
                    <strong>${this.t('settings_page.search_providers.billing_title')}</strong>
                    <span>${this.t('settings_page.search_providers.billing_platform')}</span>
                    <span>${this.t('settings_page.search_providers.billing_company')}</span>
                    <span>${this.t('settings_page.search_providers.billing_system')}</span>
                </div>
            </section>
            <section>
                <div class="search-provider-grid">
                    ${orderedProviders.map((provider) => this._renderSearchProviderCard(provider))}
                </div>
            </section>
        `;
    }

    _modelScoreKey(row: Record<string, unknown>) {
        return `${scoreField(row, 'capability')}\n${scoreField(row, 'provider')}\n${scoreField(row, 'model_id')}`;
    }

    _modelScoreDraft(row: Record<string, unknown>): ModelScoreDraft {
        const key = this._modelScoreKey(row);
        const saved = this._modelScoreDrafts[key];
        if (saved !== undefined) {
            return saved;
        }
        if (typeof row.editorial_prior !== 'number') {
            throw new Error('model scoring: editorial_prior must be a number');
        }
        if (typeof row.enabled !== 'boolean') {
            throw new Error('model scoring: enabled must be boolean');
        }
        const note = row.note === null || row.note === undefined ? '' : row.note;
        if (typeof note !== 'string') {
            throw new Error('model scoring: note must be a string');
        }
        return {
            provider: scoreField(row, 'provider'),
            model_id: scoreField(row, 'model_id'),
            capability: scoreField(row, 'capability'),
            enabled: row.enabled,
            note,
            editorial_prior: row.editorial_prior,
        };
    }

    _renderScore(row: Record<string, unknown>, score: number) {
        if (!isPlainRecord(row.score_breakdown)) throw new Error('model scoring: invalid breakdown');
        const fmt = new Intl.NumberFormat(this.platformLocale, { maximumFractionDigits: 2 });
        const parts = Object.entries(row.score_breakdown).filter(([name, value]) =>
            !name.startsWith('aa_') && name !== 'computed_score' && value !== 0);
        const line = (label: string, value: unknown) => typeof value === 'number'
            ? html`<div class="between"><span>${this.t('settings_page.model_scoring.' + label)}</span><b>${fmt.format(value)}</b></div>`
            : nothing;
        return html`<details class="rank-detail">
            <summary>${this.t('settings_page.model_scoring.calculation')} · ${fmt.format(score)}</summary>
            ${line('col_intelligence', row.intelligence_index)}
            ${line('col_coding', row.coding_index)}
            ${line('col_agentic', row.agentic_index)}
            ${parts.map(([key, value]) => line(key === 'editorial_prior' ? 'col_editorial_prior' : key, value))}
        </details>`;
    }

    _setModelScoreDraft(row: Record<string, unknown>, patch: Partial<ModelScoreDraft>) {
        const key = this._modelScoreKey(row);
        this._modelScoreDrafts = {
            ...this._modelScoreDrafts,
            [key]: {
                ...this._modelScoreDraft(row),
                ...patch,
            },
        };
    }

    _scoreErrorClassLabel(errorClass: string) {
        return llmProviderErrorClassLabel((key: string) => this.t(key), errorClass);
    }

    _scoreAvailabilityLabel(row: Record<string, unknown>) {
        if (row.availability === 'available') {
            return this.t('settings_page.model_scoring.status_available');
        }
        if (row.availability === 'disabled') {
            return this.t('settings_page.model_scoring.status_disabled');
        }
        if (row.availability === 'not_configured') {
            return this.t('settings_page.model_scoring.status_not_configured');
        }
        if (row.availability === 'cooldown') {
            if (typeof row.cooldown_seconds === 'number') {
                return `${this.t('settings_page.model_scoring.status_cooldown')} ${formatDurationSeconds(row.cooldown_seconds)}`;
            }
            return this.t('settings_page.model_scoring.status_cooldown');
        }
        throw new Error(`model scoring: unknown availability ${row.availability}`);
    }

    _scoreStatusHint(row: Record<string, unknown>) {
        const parts: string[] = [];
        if (typeof row.error_class === 'string') {
            parts.push(this._scoreErrorClassLabel(row.error_class));
        }
        if (typeof row.error_text === 'string' && row.error_text !== '') {
            parts.push(row.error_text);
        }
        return parts.join('\n');
    }

    private _rankText(key: string) {
        return this.t('settings_page.model_scoring.' + key);
    }

    private _chooseRank(key: string) {
        this._rankingKey = key;
        this._resetPending = false;
    }

    private async _submitRank(row: Record<string, unknown> | undefined, remove = false) {
        const draft = row ? this._modelScoreDraft(row) : this._modelScoreNew;
        const provider = draft.provider.trim();
        const model_id = draft.model_id.trim();
        if (!provider || !model_id) return;
        const id = { provider, model_id, capability: draft.capability };
        const op = remove ? this._scoreDelete : this._scoreUpsert;
        if (this._scoreDelete.busy || this._scoreUpsert.busy) return;
        const selection = this._rankingKey;
        const query = this._rankQuery;
        const filter = this._scoreStatusFilter;
        const result = await op.run(remove ? id : { ...id, enabled: draft.enabled,
            editorial_prior: draft.editorial_prior, note: draft.note.trim() || null });
        if (result === null || op.error) return;
        const key = this._modelScoreKey(id);
        const drafts = { ...this._modelScoreDrafts };
        delete drafts[key];
        this._modelScoreDrafts = drafts;
        if (!row) this._modelScoreNew = emptyModelScore();
        if (selection !== this._rankingKey || query !== this._rankQuery || filter !== this._scoreStatusFilter) return;
        this._chooseRank(key);
        if (!row) {
            this._rankQuery = '';
            this._scoreStatusFilter = 'all';
        }
    }

    private _refreshFeedback(refreshing: boolean) {
        if (refreshing) return html`<p role="status" class="muted">${this._rankText('refreshing')}</p>`;
        if (this._scoreRefreshCache.error) return html`<p role="alert" class="rank-error">${this._rankText('refresh_failed')}</p>`;
        const failed = this._scoreRefreshCache.lastResult;
        if (!failed) return nothing;
        return failed.length
            ? html`<p role="status" class="rank-reasons">${this.t('settings_page.model_scoring.refresh_partial', { providers: failed.join(', ') })}</p>`
            : html`<p role="status" class="muted">${this._rankText('refreshed')}</p>`;
    }

    private _openProviderAccess(provider: string) {
        const panel = this.renderRoot.querySelector<HTMLDetailsElement>('.rank-providers');
        const strip = panel?.querySelector('llm-provider-status-strip');
        if (!panel || !(strip instanceof LlmProviderStatusStrip)) throw new Error('Missing provider controls');
        panel.toggleAttribute('open', true);
        void strip.openProvider(provider);
    }

    private _rankStatus(row: RankedModel) {
        const reason = row.access.restrictions[0];
        if (row.enabled && reason) {
            const label = reason === 'spend_unconfirmed' ? 'status_unconfirmed' : reason === 'quota_wait' ? 'status_quota' : reason;
            return html`<span class="rank-state" data-tone="restricted" title=${this._rankText('hint_' + reason)}>${this._rankText(label)}</span>`;
        }
        const health = row.availability === 'available' ? row.chat_health : null;
        const tone = health === 'degraded' || health === 'insufficient' ? health
            : row.availability === 'cooldown' && typeof row.error_class === 'string' && llmProviderErrorClassIsBlocking(row.error_class)
                ? 'error' : row.availability;
        const label = tone === 'insufficient' || tone === 'degraded' ? this._rankText(tone) : this._scoreAvailabilityLabel(row);
        return html`<span class="rank-state" data-tone=${tone}>${label}</span>`;
    }

    private _latency(row: Record<string, unknown>) {
        return typeof row.chat_p90_ms === 'number'
            ? Math.ceil(row.chat_p90_ms) + ' ' + this.t('settings_page.model_scoring.ms') : '—';
    }

    private _rankContext(row: RankedModel) {
        const tokens = row.access.context_length;
        return tokens === null ? this._rankText('window_missing')
            : new Intl.NumberFormat(this.platformLocale).format(tokens) + ' ' + this._rankText('tokens');
    }

    private _rankEditor(items: RankedModel[], row?: RankedModel) {
        const draft = row ? this._modelScoreDraft(row) : this._modelScoreNew;
        const busy = this._scoreUpsert.busy || this._scoreDelete.busy;
        const update = (patch: Partial<ModelScoreDraft>) => {
            if (row) this._setModelScoreDraft(row, patch);
            else this._modelScoreNew = { ...this._modelScoreNew, ...patch };
        };
        const field = (name: 'provider' | 'model_id' | 'enabled' | 'editorial_prior' | 'note', label: string) => {
            const kind = name === 'enabled' ? 'boolean' : name === 'editorial_prior' ? 'number' : 'string';
            return html`<platform-field type=${kind} mode="edit" data-field=${name} .label=${this._rankText(label)}
                .value=${draft[name]} ?disabled=${busy}
                @change=${(e: CustomEvent<{value: unknown}>) => {
                    const value = e.detail.value;
                    if (typeof value === kind) update({ [name]: value });
                }}></platform-field>`;
        };
        const duplicate = !row && items.find(item =>
            item.provider === draft.provider.trim() && item.model_id === draft.model_id.trim());
        const validPrior = Math.abs(draft.editorial_prior) <= 5;
        const valid = !duplicate && draft.provider.trim() && draft.model_id.trim() && validPrior;
        const changed = !row || draft.enabled !== row.enabled || draft.editorial_prior !== row.editorial_prior
            || draft.note !== (row.note ?? '');
        const error = row && this._scoreStatusHint(row);
        return html`<aside class="inspector" aria-label=${row ? draft.model_id : this.t('settings_page.model_scoring.add_title')}>
            ${row ? html`
                <div>
                    <div class="between"><span class="muted">${row.access.origin === 'local' ? this._rankText('origin_local') : draft.provider}</span>${this._rankStatus(row)}</div>
                    <h3>${draft.model_id}</h3>
                    <p class="rank-origin">${row.access.origin === 'local' ? nothing : this._rankText('origin_' + row.access.origin) + ' · '}${this._rankContext(row)}</p>
                </div>
                ${row.access.restrictions.length ? html`
                    <div class="rank-reasons">
                        <strong>${this._rankText('excluded')}</strong>
                        <ul>${row.access.restrictions.map(reason => html`<li>${this._rankText('hint_' + reason)}</li>`)}</ul>
                        ${row.access.restrictions.some(reason => reason.startsWith('spend_')) ? html`
                            <platform-button variant="ghost" data-action="provider-access"
                                @click=${() => this._openProviderAccess(row.provider)}>${this._rankText('review_spend')}</platform-button>
                        ` : nothing}
                    </div>` : nothing}
                ${error ? html`<p role="status">${error}</p>` : nothing}
                <div class="rank-metrics">
                    <small>${this._rankText('window')}</small>
                    <div><span class="muted">${this.t('settings_page.model_scoring.samples')}</span><strong>${row.chat_samples ?? '—'}</strong></div>
                    <div><span class="muted">${this.t('settings_page.model_scoring.failures')}</span><strong>${row.chat_failures ?? '—'}</strong></div>
                    <div><span class="muted">${this.t('settings_page.model_scoring.p90')}</span><strong>${this._latency(row)}</strong></div>
                </div>
                ${this._renderScore(row, Number(row.score))}
            ` : html`<h3>${this.t('settings_page.model_scoring.add_title')}</h3>${field('provider','col_provider')}${field('model_id','col_model')}`}
            ${row?.access.origin === 'local' ? html`<p class="muted">${this._rankText('local_hint')}</p>` : html`
            ${duplicate ? html`<platform-button variant="secondary" data-action="open-existing" @click=${() => {
                this._rankQuery = '';
                this._scoreStatusFilter = 'all';
                this._chooseRank(this._modelScoreKey(duplicate));
            }}>${this.t('settings_page.model_scoring.open_existing')}</platform-button>` : nothing}
            <div class="rank-settings">
                ${field('enabled', 'include')}
                ${field('editorial_prior', 'col_editorial_prior')}
                ${!validPrior ? html`<p class="rank-error" role="alert">${this.t('settings_page.model_scoring.invalid_adjustment')}</p>` : nothing}
                ${field('note', 'col_note')}
            </div>
            ${this._resetPending && row ? html`
                <p role="alert">${this.t('settings_page.model_scoring.reset_hint')}</p>
                <div class="between">
                    <platform-button variant="secondary" ?disabled=${busy} @click=${() => { this._resetPending = false; }}>${this.t('settings_page.model_scoring.cancel')}</platform-button>
                    <platform-button variant="danger" .loading=${this._scoreDelete.busy}
                        @click=${() => this._submitRank(row, true)}>${this.t('settings_page.model_scoring.reset')}</platform-button>
                </div>` : html`
                <div class="between">
                    ${row && row.has_overlay_row ? html`<platform-button variant="ghost" ?disabled=${busy}
                        @click=${() => { this._resetPending = true; }}>${this.t('settings_page.model_scoring.reset')}</platform-button>` : !row
                        ? html`<platform-button variant="secondary" @click=${() => this._chooseRank('')}>${this.t('settings_page.model_scoring.cancel')}</platform-button>`
                        : nothing}
                    <platform-button data-action="save-score" .loading=${this._scoreUpsert.busy}
                        ?disabled=${busy || !changed || !valid} @click=${() => this._submitRank(row)}>${this._rankText(row ? 'save' : 'add')}</platform-button>
                </div>`}
            `}
        </aside>`;
    }

    _renderModelScoringTab() {
        const result = this._scoreLoad.lastResult;
        if (!result) return this._scoreLoad.error
            ? html`<div role="alert" class="ranking">
                <p class="rank-error">${this._rankText('load_failed')}</p>
                <platform-button @click=${() => this._scoreLoad.run()}>${this.t('settings_page.model_scoring.retry')}</platform-button>
            </div>`
            : html`<platform-empty-state loading></platform-empty-state>`;
        const items = result.items;
        const query = this._rankQuery.trim().toLowerCase();
        const matches = items.filter(row => !query || [row.provider, row.model_id, this._rankText('origin_' + row.access.origin)]
            .join(' ').toLowerCase().includes(query));
        const filters = [
            { key: 'all', rows: matches },
            { key: 'price', rows: matches.filter(row => row.access.origin === 'zero_price') },
            { key: 'auto', rows: matches.filter(row => row.in_auto) },
            { key: 'blocked', rows: matches.filter(row => !row.in_auto || row.chat_health === 'degraded') },
        ];
        const visible = filters.find(filter => filter.key === this._scoreStatusFilter)?.rows;
        if (!visible) throw new Error('Invalid ranking filter');
        const emptyLabel = query ? 'no_matches' : !items.length ? 'empty' : 'empty_' + this._scoreStatusFilter;
        const available = items.filter(row => row.in_auto).length;
        const observed = items.filter(row => row.access.origin === 'zero_price').length;
        const pending = result.providers.filter(({ diagnostics: d }) =>
            d && d.key_count > 0 && !d.managed && d.spend !== 'confirmed',
        ).length;
        const creating = this._rankingKey === 'new';
        const selected = visible.find(row => this._modelScoreKey(row) === this._rankingKey) ?? visible[0];
        const maximum = Math.max(1, ...items.map(row => Number(row.score)));
        const fmt = new Intl.NumberFormat(this.platformLocale, { maximumFractionDigits: 1 });
        const refreshing = this._scoreRefreshCache.busy || this._scoreLoad.busy;
        return html`<section class="ranking">
            <div class="between rank-title">
                <div>
                    <h2>${this.t('settings_page.model_scoring.title')}</h2>
                    <p class="muted rank-summary" role="status">
                        <span>${this._rankText('found')} <b>${items.length}</b></span>
                        <span>${this._rankText('origin_zero_price')} <b>${observed}</b></span>
                        <span>${this._rankText('ready')} <b>${available}</b></span>
                    </p>
                </div>
                <div class="cluster">
                    <platform-button toolbar variant="secondary" .loading=${this._scoreProbe.busy} @click=${() => this._scoreProbe.run()}>${this.t('settings_page.model_scoring.probe_now')}</platform-button>
                    <platform-button toolbar variant="secondary" icon="refresh" aria-label=${this.t('settings_page.model_scoring.refresh_cache')}
                        .loading=${refreshing}
                        @click=${() => this._scoreRefreshCache.run()}>${this.t('settings_page.model_scoring.refresh_cache')}</platform-button>
                    <platform-button toolbar data-action="new-score" icon="plus" aria-label=${this.t('settings_page.model_scoring.add')} @click=${() => this._chooseRank('new')}>${this.t('settings_page.model_scoring.add')}</platform-button>
                </div>
            </div>
            ${this._refreshFeedback(refreshing)}
            ${result.providers.length ? html`
                <details class="rank-providers">
                    <summary>
                        <span>${this._rankText('connections')} <b>${result.providers.length}</b></span>
                        ${pending ? html`<span class="rank-review">${this._rankText('pending_review')} · ${pending}</span>` : nothing}
                    </summary>
                    <llm-provider-status-strip .providers=${result.providers}></llm-provider-status-strip>
                </details>` : nothing}
            <div class="workbench" ?data-empty=${!visible.length && !creating} ?data-creating=${creating}
                ?data-expanded=${creating || visible.some(row => this._modelScoreKey(row) === this._rankingKey)}>
                <div class="pool">
                    <div class="between rank-toolbar">
                        <platform-field toolbar type="string" mode="edit" data-field="search" .placeholder=${this.t('settings_page.model_scoring.find')}
                            aria-label=${this.t('settings_page.model_scoring.find')} .value=${this._rankQuery} @change=${(e: CustomEvent<{value: string}>) => {
                                this._rankQuery = e.detail.value;
                                this._chooseRank('');
                            }}></platform-field>
                        <div class="score-filter">
                            ${filters.map(({ key, rows }) => html`<button type="button" aria-pressed=${String(key === this._scoreStatusFilter)}
                                @click=${() => { this._scoreStatusFilter = key; this._chooseRank(''); }}>
                                ${this._rankText('filter_' + key)} <b>${rows.length}</b>
                            </button>`)}
                        </div>
                    </div>
                    <div class="rank-grid rank-head">
                        <span>${this.t('settings_page.model_scoring.col_model')}</span><span>${this.t('settings_page.model_scoring.col_status')}</span><span>${this.t('settings_page.model_scoring.col_score')}</span><span>${this.t('settings_page.model_scoring.p90')}</span>
                    </div>
                    ${visible.map(row => {
                        const name = scoreField(row, 'model_id');
                        const key = this._modelScoreKey(row);
                        return html`<button class="rank-grid rank-row" type="button" title=${name}
                            aria-pressed=${String(!creating && row === selected)}
                            @click=${() => this._chooseRank(this._rankingKey === key && this.clientWidth <= 980 ? '' : key)}>
                            <span class="rank-name">
                                <span aria-hidden="true" class="monogram">${name.split('/').at(-1)?.slice(0, 2).toUpperCase()}</span>
                                <span><strong>${name}</strong><small>${row.access.origin === 'local' ? this._rankText('origin_local') : row.provider}
                                    ${row.access.context_length === null ? nothing : ' · ' + this._rankContext(row)}${this._modelScoreDrafts[key] ? ' · ' + this.t('settings_page.model_scoring.draft') : ''}</small></span>
                            </span>
                            ${this._rankStatus(row)}
                            <span class="rank-score">${fmt.format(Number(row.score))}<meter aria-hidden="true" min="0" max=${maximum} value=${row.score}></meter></span>
                            <span><span class="mobile-latency">p90 · </span>${this._latency(row)}</span>
                        </button>`;
                    })}
                    ${visible.length ? nothing : html`<div class="rank-empty" role="status">${this._rankText(emptyLabel)}</div>`}
                </div>
                ${creating || selected ? this._rankEditor(items, creating ? undefined : selected) : nothing}
            </div>
            <details class="rank-info disclosure-row"><summary>${this.t('settings_page.model_scoring.method')}</summary><p>${this.t('settings_page.model_scoring.help')}</p><p>${this.t('settings_page.model_scoring.providers_help')}</p></details>
        </section>`;
    }

    _renderSecurityTab() {
        return html`
            <div class="two-col">
                <section>
                    <h3>${this.t('settings_page.security_title')}</h3>
                    <div class="section-help">${this.t('settings_page.security_info')}</div>
                    <platform-empty-state icon="smartphone" title=${this.t('settings_page.sessions_placeholder')}></platform-empty-state>
                </section>
                <section>
                    <h3>${this.t('settings_page.oauth_title')}</h3>
                    <div class="section-help">${this.t('settings_page.oauth_info')}</div>
                    <platform-empty-state icon="key" title=${this.t('settings_page.oauth_empty')}></platform-empty-state>
                </section>
            </div>
        `;
    }

    _renderIntegrationsTab() {
        return html`
            <section>
                <h3>${this.t('settings_page.integrations_title')}</h3>
                <div class="section-help">${this.t('settings_page.integrations_info')}</div>
                <div class="integration-grid">
                    ${INTEGRATION_LIST.map((it) => html`
                        <div class="integration-card">
                            <div class="integration-name">${it.id}</div>
                            <div class="integration-id">${it.route}</div>
                            <button class="btn btn-ghost"
                                @click=${() => this.navigate(it.route)}
                            >${this.t('settings_page.connect')}</button>
                        </div>
                    `)}
                </div>
            </section>
        `;
    }

    override render(): TemplateResult {
        const company = this._load.lastResult;
        if (company === null || company === undefined) {
            return html`
                <page-header title=${this.t('settings_page.title')}></page-header>
                <platform-empty-state loading></platform-empty-state>
            `;
        }
        if (!isPlainRecord(company)) {
            throw new Error('settings-page: company must be an object');
        }
        return html`
            <page-header title=${this.t('settings_page.title')}></page-header>
            ${this._renderTabs()}
            ${this._activeTab === 'company' ? this._renderCompanyTab(company) : ''}
            ${this._activeTab === 'ai_providers' ? html`<company-ai-providers></company-ai-providers>` : ''}
            ${this._activeTab === 'search_providers' ? this._renderSearchProvidersTab() : ''}
            ${this._activeTab === 'provider_balances' && canViewBalances(company)
                ? html`<provider-balances></provider-balances>` : nothing}
            ${this._activeTab === 'model_scoring' ? this._renderModelScoringTab() : ''}
            ${this._activeTab === 'security' ? this._renderSecurityTab() : ''}
            ${this._activeTab === 'integrations' ? this._renderIntegrationsTab() : ''}
            ${this._activeTab === 'storages' ? this._renderStoragesTab() : ''}
        `;
    }
}

customElements.define('frontend-settings-page', FrontendSettingsPage);
