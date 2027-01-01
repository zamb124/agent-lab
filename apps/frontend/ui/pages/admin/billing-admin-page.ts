/**
 * Страница admin billing (system): scope компании, каталог цен, правила settlement, usage.
 */
import { formatPlatformDateTime } from '@platform/lib/utils/format-platform-date.js';
import { responsiveTableStyles } from '@platform/lib/styles/shared/records.styles.js';
import { html, css } from 'lit';
import { FrontendPaymentLedger } from './payment-ledger.js';
import { formatBillingNumber } from '@platform/lib/utils/company-prices.js';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-empty-state.js';
import { PlatformField } from '@platform/lib/components/fields/platform-field.js';
import { InstantFields } from '@platform/lib/components/fields/platform-field-date.js';
import '@platform/lib/components/fields/platform-field-shell.js';
import '@platform/lib/components/platform-help-hint.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-json-editor.js';
import { FrontendSystemAccessModal } from '../../modals/system-access-modal.js';
import { FrontendBalanceGrantModal } from '../../modals/balance-grant-modal.js';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';

interface BillingChoice { value: string; label: string }

interface PriceRow {
    category: string;
    resource_name: string;
    price: string;
}

interface BillingMatch {
    attribute_equals: Record<string, unknown>;
    attribute_regex: Record<string, unknown>;
    attribute_keys_present: unknown[];
    [key: string]: unknown;
}

interface BillingRule {
    match: BillingMatch;
    [key: string]: unknown;
}

interface BillingRulesDoc {
    version: unknown;
    application_mode: unknown;
    rules: BillingRule[];
    [key: string]: unknown;
}

interface PricingLayerRow {
    category: string;
    resource_name: string;
    static_base: number | null;
    global_override: number | null;
    company_override: number | null;
    base_effective: number | null;
    tariff_multiplier: number | null;
    unit_effective: number | null;
    source: string;
}

function billingMatch(value: unknown): BillingMatch {
    const match: BillingMatch = {
        attribute_equals: {},
        attribute_regex: {},
        attribute_keys_present: [],
    };
    if (!isPlainRecord(value)) return match;
    for (const [key, field] of Object.entries(value)) match[key] = field;
    if (!isPlainRecord(match.attribute_equals)) match.attribute_equals = {};
    if (!isPlainRecord(match.attribute_regex)) match.attribute_regex = {};
    if (!Array.isArray(match.attribute_keys_present)) match.attribute_keys_present = [];
    return match;
}

function billingRule(value: Record<string, unknown>): BillingRule {
    const rule: BillingRule = { match: billingMatch(value.match) };
    for (const [key, field] of Object.entries(value)) {
        if (key === 'match') continue;
        rule[key] = field;
    }
    return rule;
}
import type { OpController, FacetsController} from '@platform/lib/base/use-resource.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

function matchFieldName(scope: string, mode: string): string | null {
    switch (scope) {
        case 'operation':
            switch (mode) {
                case 'prefix':
                    return 'operation_name_prefix';
                case 'equals':
                    return 'operation_name_equals';
                case 'regex':
                    return 'operation_name_regex';
                default:
                    return null;
            }
        case 'service':
            switch (mode) {
                case 'equals':
                    return 'service_name_equals';
                case 'regex':
                    return 'service_name_regex';
                default:
                    return null;
            }
        case 'event':
            switch (mode) {
                case 'equals':
                    return 'event_type_equals';
                case 'regex':
                    return 'event_type_regex';
                default:
                    return null;
            }
        default:
            return null;
    }
}

function matchModeFields(scope: string): string[] | null {
    switch (scope) {
        case 'operation':
            return ['operation_name_prefix', 'operation_name_equals', 'operation_name_regex'];
        case 'service':
            return ['service_name_equals', 'service_name_regex'];
        case 'event':
            return ['event_type_equals', 'event_type_regex'];
        default:
            return null;
    }
}

function nestedRecord(source: unknown, field: string): Record<string, unknown> | null {
    if (!isPlainRecord(source)) return null;
    const value = source[field];
    return isPlainRecord(value) ? value : null;
}

function displayText(value: unknown): string {
    if (value === undefined || value === null || value === false || value === 0 || value === '') return '';
    if (typeof value === 'number' && !Number.isFinite(value)) return '';
    return String(value);
}

function firstText(values: readonly unknown[]): string {
    for (const value of values) {
        const text = displayText(value);
        if (text.length > 0) return text;
    }
    return '';
}

function objectList(value: unknown, label: string): Record<string, unknown>[] {
    if (value === undefined || value === null) return [];
    if (!Array.isArray(value)) throw new Error(`${label} must be an array`);
    const rows: Record<string, unknown>[] = [];
    for (const item of value) {
        if (!isPlainRecord(item)) throw new Error(`${label} item must be an object`);
        rows.push(item);
    }
    return rows;
}

const COMPANIES_PAGE_SIZE = 50;

const TABS = Object.freeze(['companies', 'transactions', 'prices_rules', 'usage']);
const BILLING_RULE_ATTR_SUGGESTIONS = Object.freeze([
    'platform.billing.quantity',
    'platform.billing.settlement_quantity_rub',
    'platform.billing.resource_name',
    'platform.billing.cost_origin',
    'platform.llm.provider',
    'platform.llm.model',
    'platform.llm.total_tokens',
    'platform.llm.input_tokens',
    'platform.llm.output_tokens',
]);

export class FrontendBillingAdminPage extends PlatformPage {
    private readonly times = new InstantFields(this);
    static override properties: PropertyDeclarations = {
        _tab: { state: true },
        _company: { state: true },
        _pricesDraft: { state: true },
        _companyPricesDraft: { state: true },
        _rulesDraft: { state: true },
        _rulesDraftError: { state: true },
        _matchModeDraft: { state: true },
        _usageFilters: { state: true },
    }
    declare _tab: string;
    declare _company: BillingChoice | null;
    declare _pricesDraft: PriceRow[] | null;
    declare _companyPricesDraft: PriceRow[] | null;
    declare _rulesDraft: string | null;
    declare _rulesDraftError: string;
    declare _matchModeDraft: Record<string, string>;
    declare _usageFilters: Record<string, string>;

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        responsiveTableStyles,
        css`
            :host { display: block; container: billing / inline-size; }

            .tabs {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-2);
                border-bottom: 1px solid var(--glass-border-subtle);
                margin-bottom: var(--space-4);
            }
            .tab {
                padding: var(--space-2) var(--space-4);
                background: transparent;
                border: none;
                color: var(--text-tertiary);
                cursor: pointer;
                font-size: var(--text-sm);
                border-bottom: 2px solid transparent;
            }
            @media (max-width: 600px) {
                .tabs {
                    display: grid;
                    grid-template-columns: repeat(2, minmax(0, 1fr));
                    gap: var(--space-1);
                }
                .tab { padding: var(--space-2) var(--space-1); }
            }
            .tab[aria-selected="true"] {
                color: var(--text-primary);
                border-bottom-color: var(--accent);
                font-weight: var(--font-semibold);
            }

            section {
                background: var(--glass-solid-subtle);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-md);
                padding: var(--space-4);
                margin-bottom: var(--space-4);
                min-width: 0;
            }
            .company-panel {
                display: grid;
                grid-template-columns: auto minmax(0, 3fr) minmax(20rem, 2fr) auto;
                align-items: center;
                gap: var(--space-4);
            }
            .company-panel platform-field, .filters platform-field { min-width: 0; }
            .scope-label {
                display: inline-flex;
                align-items: center;
                gap: var(--space-2);
                color: var(--text-primary);
                font-size: var(--text-sm);
                font-weight: var(--font-semibold);
            }
            .scope-label platform-icon { color: var(--accent); }
            .scope-note {
                min-width: 0;
                overflow-wrap: anywhere;
                font-size: var(--text-sm);
                line-height: 1.4;
                color: var(--text-secondary);
            }
            .scope-note:last-child { grid-column: 3 / -1; }
            .scope-note code { font-size: var(--text-xs); user-select: all; }
            @container billing (max-width: 54rem) {
                .company-panel { grid-template-columns: minmax(0, 1fr) auto; gap: var(--space-2) var(--space-3); }
                .company-panel :is(.scope-label, platform-field, .scope-note:last-child) { grid-column: 1 / -1; }
            }
            @container billing (max-width: 26rem) {
                .company-panel { grid-template-columns: minmax(0, 1fr); }
            }
            .tab { min-height: var(--control-min-tap-target); }
            .tab:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }

            .section-head {
                display: flex;
                flex-wrap: wrap;
                justify-content: space-between;
                gap: var(--space-3);
                align-items: center;
                margin-bottom: var(--space-3);
            }
            .section-title {
                font-size: var(--text-lg);
                font-weight: var(--font-semibold);
                color: var(--text-primary);
                margin-bottom: var(--space-1);
            }
            .section-subtitle,
            .hint {
                color: var(--text-tertiary);
                font-size: var(--text-xs);
                line-height: 1.45;
            }
            .section-subtitle { max-width: 760px; }
            .stack { display: flex; flex-direction: column; gap: var(--space-4); }
            .actions {
                display: flex;
                gap: var(--space-2);
                margin-top: var(--space-3);
                flex-wrap: wrap;
                align-items: center;
            }

            .records-table { table-layout: auto; font-size: var(--text-sm); }
            .company-identity {
                display: grid;
                gap: var(--space-1);
                min-width: 0;
                font-size: var(--text-xs);
                color: var(--text-secondary);
            }
            .company-identity strong { color: var(--text-primary); font-size: var(--text-sm); }
            .company-identity code { color: var(--text-tertiary); user-select: all; }
            .record-controls .actions { margin-top: 0; }
            .record-controls button { white-space: nowrap; }
            @container billing (min-width: 48rem) {
                .records-table :is(th, td) { padding-inline: var(--space-2); }
                .records-table :is(th, td):first-child { padding-inline-start: var(--space-3); }
                .records-table :is(th, td):last-child { padding-inline-end: var(--space-3); }
                .records-table th { letter-spacing: normal; overflow-wrap: normal; }
                .balances td:first-child { min-width: 10rem; }
                .balances td:nth-child(2), .rates td:first-child { white-space: nowrap; }
                .balances :is(th, td):nth-child(n+3):nth-child(-n+5),
                .rates :is(th, td):nth-child(n+3):not(:last-child) {
                    text-align: end;
                    font-variant-numeric: tabular-nums;
                    white-space: nowrap;
                }
                .balances :is(th, td):last-child { padding-inline-start: var(--space-4); }
                .rates td:nth-child(2) { min-width: 7rem; }
                .rates :is(th, td):last-child { text-align: center; }
            }
            td.mono {
                font-family: var(--font-mono);
                color: var(--text-secondary);
                overflow-wrap: anywhere;
            }
            .source {
                display: inline-flex;
                align-items: center;
                min-height: 22px;
                padding: 0 var(--space-2);
                border-radius: var(--radius-sm);
                font-size: var(--text-xs);
                border: 1px solid var(--glass-border-subtle);
                background: var(--glass-solid-medium);
                color: var(--text-secondary);
            }
            .source.company, .unit-price { color: var(--accent); background: var(--accent-subtle); }
            .source.company { border-color: color-mix(in srgb, currentColor 28%, transparent); }
            .unit-price { font-weight: var(--font-semibold); font-variant-numeric: tabular-nums; }
            .stack section { min-width: 0; margin-bottom: 0; }
            .stack td { font-variant-numeric: tabular-nums; }
            @media (max-width: 760px) {
                .stack .section-head { flex-direction: column; align-items: flex-start; }
                .stack .badge-row { justify-content: flex-start; }
                .stack .source { justify-self: start; max-width: 100%; }
                .stack td.unit-price { padding: var(--space-2); border-radius: var(--radius-sm); }
            }
            .badge-row {
                display: flex;
                gap: var(--space-2);
                flex-wrap: wrap;
                justify-content: flex-end;
            }

            .filters {
                display: grid;
                grid-template-columns: repeat(2, minmax(0, 1fr));
                gap: var(--space-3);
                margin-bottom: var(--space-3);
            }
            .field {
                display: flex;
                flex-direction: column;
                gap: var(--space-1);
                position: relative;
                min-width: 0;
            }
            .field label {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                text-transform: uppercase;
                letter-spacing: 0.04em;
            }
            .summary-row {
                display: grid;
                grid-template-columns: repeat(4, minmax(0, 1fr));
                gap: var(--space-3);
                margin-bottom: var(--space-3);
            }
            .summary-item {
                padding: var(--space-3);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-sm);
                background: var(--glass-solid-medium);
                min-width: 0;
            }
            .summary-value {
                display: block;
                color: var(--text-primary);
                font-weight: var(--font-semibold);
                font-size: var(--text-lg);
                overflow-wrap: anywhere;
            }
            .summary-label {
                display: block;
                color: var(--text-tertiary);
                font-size: var(--text-xs);
                margin-top: var(--space-1);
            }
            .rules-error {
                color: var(--error);
                font-size: var(--text-sm);
                margin-top: var(--space-2);
            }
            .rule-list {
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
            }
            .rule-card {
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-md);
                background: var(--glass-solid-medium);
                padding: var(--space-2);
            }
            .rule-card:focus {
                outline: var(--focus-outline);
            }
            .rule-card-head {
                display: flex;
                justify-content: space-between;
                gap: var(--space-2);
                align-items: flex-start;
                margin-bottom: var(--space-2);
            }
            .rule-title {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                min-width: 0;
                color: var(--text-primary);
                font-weight: var(--font-semibold);
            }
            .rule-grid {
                display: grid;
                grid-template-columns: repeat(5, minmax(0, 1fr));
                gap: var(--space-2);
            }
            .match-grid {
                display: grid;
                grid-template-columns: repeat(3, minmax(0, 1fr));
                column-gap: var(--space-2);
                row-gap: var(--space-2);
                margin-top: var(--space-2);
                align-items: end;
            }
            .rule-subtitle platform-help-hint {
                flex-shrink: 0;
            }
            .match-combo-control {
                display: grid;
                grid-template-columns: auto minmax(0, 1fr);
                gap: var(--space-1);
                align-items: center;
                box-sizing: border-box;
            }
            .match-mode-picker {
                display: inline-flex;
                align-items: center;
                gap: 2px;
                align-self: stretch;
                padding-right: var(--space-1);
                border-right: 1px solid var(--glass-border-subtle);
                box-sizing: border-box;
            }
            .match-mode-btn {
                width: var(--inline-action-size);
                height: var(--inline-action-size);
                min-width: 24px;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                padding: 0;
                border: 1px solid transparent;
                border-radius: var(--radius-full);
                background: transparent;
                color: var(--text-tertiary);
                cursor: pointer;
            }
            .match-mode-btn:hover,
            .match-mode-btn:focus-visible {
                color: var(--text-primary);
                background: var(--glass-solid-medium);
                border-color: var(--glass-border-subtle);
                outline: none;
            }
            .match-mode-btn[aria-pressed="true"] {
                color: var(--accent);
                background: color-mix(in srgb, var(--accent) 13%, transparent);
                border-color: color-mix(in srgb, var(--accent) 38%, transparent);
            }
            .match-value-input {
                padding: 0 var(--space-2);
            }
            .rule-subsection {
                margin-top: var(--space-2);
                padding-top: var(--space-2);
                border-top: 1px solid var(--glass-border-subtle);
            }
            .rule-subtitle {
                display: flex;
                align-items: center;
                gap: var(--space-1);
                color: var(--text-secondary);
                font-size: var(--text-xs);
                font-weight: var(--font-semibold);
                text-transform: uppercase;
                letter-spacing: 0.04em;
                margin-bottom: var(--space-2);
            }
            .kv-editor-row {
                display: grid;
                grid-template-columns: minmax(160px, 1fr) minmax(180px, 1fr) auto;
                gap: var(--space-2);
                align-items: end;
                margin-bottom: var(--space-2);
            }
            .present-row {
                display: grid;
                grid-template-columns: minmax(220px, 1fr) auto;
                gap: var(--space-2);
                align-items: end;
                margin-bottom: var(--space-2);
            }
            .rule-card .btn {
                min-height: 30px;
                padding: var(--space-1) var(--space-2);
                font-size: var(--text-xs);
            }
            .rule-card platform-field {
                min-width: 0;
            }
            .json-details {
                margin-top: var(--space-4);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-sm);
                overflow: hidden;
            }
            .json-details summary {
                cursor: pointer;
                padding: var(--space-3);
                color: var(--text-primary);
                font-weight: var(--font-semibold);
                background: var(--glass-solid-medium);
            }
            .json-details platform-json-editor {
                border: none;
                border-radius: 0;
            }

            @media (max-width: 900px) {
                .filters,
                .summary-row,
                .rule-grid,
                .match-grid,
                .kv-editor-row,
                .present-row {
                    grid-template-columns: 1fr;
                }
            }
        `,
    ];

    constructor() {
        super();
        this._tab = 'companies';
        this._company = null;
        this._pricesDraft = null;
        this._companyPricesDraft = null;
        this._rulesDraft = null;
        this._rulesDraftError = '';
        this._matchModeDraft = {};
        this._usageFilters = {};
        this._pendingRuleScrollId = null;

        this._companies = this.useOp('frontend/admin_billing_companies');
        this._pricesGlobal = this.useOp('frontend/admin_billing_prices_global_load');
        this._pricesGlobalSave = this.useOp('frontend/admin_billing_prices_global_update');
        this._companyPrices = this.useOp('frontend/admin_billing_company_prices_load');
        this._companyPricesSave = this.useOp('frontend/admin_billing_company_prices_update');
        this._rules = this.useOp('frontend/admin_billing_rules_load');
        this._rulesSave = this.useOp('frontend/admin_billing_rules_update');
        this._rulesDefault = this.useOp('frontend/admin_billing_rules_default_load');
        this._usage = this.useOp('frontend/admin_billing_usage_load');
        this._facets = this.useFacets('frontend/admin_billing_facets');
        this._systemAccessLeave = this.useOp('frontend/admin_system_access_leave');

        this._loadedTabs = new Set();
    }
    private _pendingRuleScrollId: string | null;
    private _companies: OpController;
    private _pricesGlobal: OpController;
    private _pricesGlobalSave: OpController;
    private _companyPrices: OpController;
    private _companyPricesSave: OpController;
    private _rules: OpController;
    private _rulesSave: OpController;
    private _rulesDefault: OpController;
    private _usage: OpController;
    private _facets: FacetsController;
    private _systemAccessLeave: OpController;
    private _loadedTabs: Set<string>;


    override platformBusReady(): void {
        this._loadTab(this._tab);
    }

    get _companyId() { return this._company?.value ?? ''; }

    private get _saving() {
        return this._companyPricesSave.busy || this._rulesSave.busy || this._pricesGlobalSave.busy;
    }

    private _overview(offset = 0) {
        return this._companies.run({
            company_id: this._companyId || undefined, limit: COMPANIES_PAGE_SIZE, offset,
        });
    }

    private async _loadTab(tab: string) {
        if (this._loadedTabs.has(tab)) return;
        this._loadedTabs.add(tab);
        if (tab === 'companies') await this._overview();
        if (tab === 'usage') await this._usage.run(this._usagePayload(0, this._usage.state.limit as number));
        if (tab === 'prices_rules') {
            if ((!this._pricesGlobal.lastResult || this._pricesGlobal.error) && !this._pricesGlobal.busy) void this._pricesGlobal.run(null);
            if (this._companyId) {
                const company_id = this._companyId;
                await Promise.all([this._companyPrices.run({ company_id }), this._rules.run({ company_id })]);
            }
        }
    }

    private async _canLeaveLedger() {
        const ledger = this.renderRoot.querySelector('frontend-payment-ledger');
        return !(ledger instanceof FrontendPaymentLedger) || ledger.canLeave();
    }

    async _selectTab(tab: string) {
        if (this._tab === tab || !(await this._canLeaveLedger())) return;
        this._tab = tab;
        void this._loadTab(tab);
    }

    private _facetOptions(facet: string): BillingChoice[] {
        return objectList(this._facets.items(facet), 'billing-admin: facets').map(({value, label}) => {
            if (typeof value !== 'string' || !value) throw new Error('billing-admin: facet value required');
            return { value, label: typeof label === 'string' && label ? label : value };
        });
    }

    private _hasCompanyDraft() {
        if (!this._companyId) return false;
        const prices = this._currentPrices;
        const rules = this._companyResult(this._rules);
        return (prices && this._companyPricesDraft !== null
            && JSON.stringify(this._companyPricesDraft) !== JSON.stringify(this._flattenPrices(prices.storage_override)))
            || (rules && this._rulesDraft !== null && this._rulesDraft !== JSON.stringify(rules.document, null, 2));
    }

    async _selectCompanyFromFacet(item: BillingChoice | null) {
        if ((item?.value ?? '') === this._companyId || this._saving) return;
        const previous = this._company;
        if (!(await this._canLeaveLedger())) return;
        if (previous && this._hasCompanyDraft() && !(await platformConfirm(
            this.t('platform_billing_page.discard_company_draft', { company: previous.label }),
            {
                confirmText: this.t('platform_billing_page.discard_changes'),
                cancelText: this.t('platform_billing_page.keep_editing'),
            },
        ))) return;
        if (previous !== this._company || this._saving || !this.isConnected) return;
        this._company = item;
        this._companyPricesDraft = null;
        this._rulesDraft = null;
        this._rulesDraftError = '';
        this._matchModeDraft = {};
        this._pendingRuleScrollId = null;
        this._loadedTabs.clear();
        await this._loadTab(this._tab);
    }

    _renderForbiddenOrUnavailable() {
        const terminal = this._companies.state && this._companies.state.terminal;
        if (terminal === 'forbidden') {
            return html`<platform-empty-state icon="lock" title=${this.t('platform_billing_page.forbidden')}></platform-empty-state>`;
        }
        if (terminal === 'unavailable') {
            return html`<platform-empty-state icon="alert-triangle" title=${this.t('platform_billing_page.unavailable')}></platform-empty-state>`;
        }
        return null;
    }

    _renderTabs() {
        return html`
            <div class="tabs" role="tablist" aria-label=${this.t('platform_billing_page.tabs_region_label')}>
                ${TABS.map((tab) => html`
                    <button
                        class="tab"
                        role="tab"
                        aria-selected=${this._tab === tab}
                        @click=${() => this._selectTab(tab)}
                    >${this.t(`platform_billing_page.tab_${tab}`)}</button>
                `)}
            </div>
        `;
    }

    private _facetField(facet: string, labelKey: string, allKey: string, selected: BillingChoice | null,
        onSelect: (item: BillingChoice | null) => void) {
        const companies = facet === 'companies';
        const options = this._facetOptions(facet);
        if (selected && !options.some(o => o.value === selected.value)) options.unshift(selected);
        const all = this.t(allKey);
        const values = [{ value: '', label: all }, ...options];
        return html`<platform-field type="enum" mode="edit" data-facet=${facet}
            .label=${companies ? '' : this.t(labelKey)} .ariaLabel=${this.t(labelKey)}
            .value=${selected?.value ?? ''}
            .placeholder=${companies ? this.t('platform_billing_page.billing_company_search_placeholder') : all}
            .config=${{
                values, remote: true, loading: this._facets.loading(facet), failed: this._facets.state.failed[facet],
                valueLabel: companies ? this.t('platform_billing_page.col_company_id') : '',
            }}
            ?disabled=${companies && this._saving}
            @enum-search=${(e: CustomEvent<{query: string}>) => this._facets.search(facet, e.detail.query.trim())}
            @change=${(e: CustomEvent<{value: string}>) => {
                const id = e.detail.value;
                const option = options.find(o => o.value === id);
                // Keep the committed selection visible until the user confirms a draft discard.
                if (companies && e.currentTarget instanceof PlatformField) {
                    e.currentTarget.value = this._companyId;
                }
                if (!id || option) onSelect(option ?? null);
            }}></platform-field>`;
    }

    _renderCompanyScope() {
        const selected = this._company;
        return html`
            <section class="company-panel">
                <span class="scope-label">
                    <platform-icon name="building" size="18"></platform-icon>
                    ${this.t('platform_billing_page.billing_scope_banner_title')}
                </span>
                ${this._facetField('companies', 'platform_billing_page.billing_scope_banner_title',
                    'platform_billing_page.scope_all', selected, item => { void this._selectCompanyFromFacet(item); })}
                <div class="scope-note" role="status">
                    ${selected ? html`ID · <code>${selected.value}</code>` : this.t('platform_billing_page.scope_hint')}
                </div>
                ${selected ? html`<button class="btn btn-secondary" ?disabled=${this._saving}
                    @click=${() => this._selectCompanyFromFacet(null)}>
                    <platform-icon name="close" size="16"></platform-icon>
                    ${this.t('platform_billing_page.scope_all')}
                </button>` : null}
            </section>
        `;
    }

    private _reloadSection(tab: string) {
        return html`<section role="alert">
            <div class="section-title">${this.t('platform_billing_page.unavailable')}</div>
            <button class="btn btn-secondary" @click=${() => {
                this._loadedTabs.delete(tab);
                void this._loadTab(tab);
            }}><platform-icon name="refresh" size="16"></platform-icon>${this.t('platform_billing_page.reload')}</button>
        </section>`;
    }

    private async _leaveCompany(id: string, company: string) {
        if (this._systemAccessLeave.busy) return;
        const confirmed = await platformConfirm(
            this.t('platform_billing_page.confirm_leave', { company, id }),
            { confirmText: this.t('platform_billing_page.system_access_leave') },
        );
        if (confirmed && this.isConnected && !this._systemAccessLeave.busy) {
            await this._systemAccessLeave.run({ company_id: id });
        }
    }

    _renderCompaniesTab() {
        const records = objectList(this._companies.state.items, 'billing-admin: companies');
        const hasMore = !!(this._companies.state && this._companies.state.hasMore);
        const offset = this._companies.state.offset;
        if (typeof offset !== 'number') throw new Error('billing-admin: offset required');
        const busy = this._companies.busy;
        const forbidden = this._renderForbiddenOrUnavailable();
        if (forbidden) return forbidden;
        if (this._companies.error) return this._reloadSection('companies');
        if (busy && records.length === 0) {
            return html`<platform-empty-state loading></platform-empty-state>`;
        }
        return html`
            <section>
                <div class="section-head">
                    <div>
                        <div class="section-title">${this.t('platform_billing_page.companies_overview_heading')}</div>
                        <div class="section-subtitle">${this.t('platform_billing_page.companies_overview_hint')}</div>
                    </div>
                    <button class="btn btn-secondary" ?disabled=${busy} @click=${() => this._overview()}>
                        <platform-icon name="refresh" size="16"></platform-icon>
                        ${this.t('platform_billing_page.reload')}
                    </button>
                </div>
                ${records.length === 0
                    ? html`<platform-empty-state icon="table" title=${this.t('platform_billing_page.empty')}></platform-empty-state>`
                    : html`
                        <div class="records-table-scroll">
                            <table class="records-table balances">
                                <thead><tr>
                                    <th>${this.t('platform_billing_page.billing_scope_banner_title')}</th>
                                    <th>${this.t('platform_billing_page.col_tariff')}</th>
                                    <th>${this.t('platform_billing_page.col_balance')}</th>
                                    <th>${this.t('platform_billing_page.col_monthly_budget')}</th>
                                    <th>${this.t('platform_billing_page.col_spent_month')}</th>
                                    <th>${this.t('platform_billing_page.col_actions')}</th>
                                </tr></thead>
                                <tbody>
                                    ${records.map((r) => {
                                        const companyId = r.company_id;
                                        if (typeof companyId !== 'string' || companyId.length === 0) {
                                            throw new Error('billing-admin: company_id required');
                                        }
                                        return html`
                                        <tr>
                                            <td data-label=${this.t('platform_billing_page.billing_scope_banner_title')}>
                                                <div class="company-identity">
                                                    <strong>${displayText(r.name)}</strong>
                                                    ${r.subdomain ? html`<span>${displayText(r.subdomain)}</span>` : null}
                                                    <code>ID · ${companyId}</code>
                                                </div>
                                            </td>
                                            <td data-label=${this.t('platform_billing_page.col_tariff')}>${this._planName(r.tariff_plan)}</td>
                                            <td data-label=${this.t('platform_billing_page.col_balance')}>${this._formatNumber(r.balance)}</td>
                                            <td data-label=${this.t('platform_billing_page.col_monthly_budget')}>${this._formatNumber(r.monthly_budget)}</td>
                                            <td data-label=${this.t('platform_billing_page.col_spent_month')}>${this._formatNumber(r.current_month_spent)}</td>
                                            <td class="record-controls">
                                                <div class="actions">
                                                    <button class="btn btn-secondary" @click=${() => this.openModal(FrontendBalanceGrantModal, { company_id: companyId, company_name: displayText(r.name) })}>
                                                        <platform-icon name="chart" size="16"></platform-icon>
                                                        ${this.t('platform_billing_page.balance_grant_button')}
                                                    </button>
                                                    ${r.system_access === 'available' || r.system_access === 'member' ? html`
                                                        <button class="btn btn-secondary" ?disabled=${this._systemAccessLeave.busy}
                                                            @click=${() => this.openModal(FrontendSystemAccessModal, {
                                                                company_id: companyId, company_name: displayText(r.name),
                                                            })}>
                                                            <platform-icon name="login" size="16"></platform-icon>
                                                            ${this.t(r.system_access === 'member'
                                                                ? 'platform_billing_page.add_role' : 'platform_billing_page.system_access_enter')}
                                                        </button>` : null}
                                                    ${r.system_access === 'member' ? html`
                                                        <button class="btn btn-secondary" ?disabled=${this._systemAccessLeave.busy}
                                                            @click=${() => this._leaveCompany(companyId, displayText(r.name))}>
                                                            <platform-icon name="logout" size="16"></platform-icon>
                                                            ${this.t('platform_billing_page.system_access_leave')}
                                                        </button>` : null}
                                                </div>
                                            </td>
                                        </tr>
                                    `;
                                    })}
                                </tbody>
                            </table>
                        </div>
                    `}
                ${hasMore ? html`<div class="actions">
                        <button class="btn primary" ?disabled=${busy}
                            @click=${() => this._overview(offset)}>
                            ${this.t('platform_billing_page.companies_load_more')}
                        </button>
                </div>` : null}
            </section>
        `;
    }

    _flattenPrices(catalog: unknown) {
        if (!isPlainRecord(catalog)) return [];
        const out: PriceRow[] = [];
        for (const [category, resources] of Object.entries(catalog)) {
            if (!resources || typeof resources !== 'object') continue;
            for (const [resource_name, price] of Object.entries(resources)) {
                out.push({ category, resource_name, price: String(price) });
            }
        }
        out.sort((a, b) => `${a.category}:${a.resource_name}`.localeCompare(`${b.category}:${b.resource_name}`));
        return out;
    }

    _catalogHas(catalog: Record<string, unknown> | null | undefined, category: string, resourceName: string) {
        if (!catalog || typeof catalog !== 'object') return false;
        const bucket = catalog[category];
        return !!(bucket && typeof bucket === 'object' && Object.prototype.hasOwnProperty.call(bucket, resourceName));
    }

    _priceSource(row: { category: string; resource_name: string }, companyOverride: Record<string, unknown> | null | undefined, globalOverride: Record<string, unknown> | null | undefined) {
        if (this._catalogHas(companyOverride, row.category, row.resource_name)) return 'company';
        if (this._catalogHas(globalOverride, row.category, row.resource_name)) return 'global';
        return 'base';
    }

    _catalogValue(catalog: Record<string, unknown> | null | undefined, category: string, resourceName: string) {
        if (!catalog || typeof catalog !== 'object') return null;
        const bucket = catalog[category];
        if (!isPlainRecord(bucket)) return null;
        if (!Object.prototype.hasOwnProperty.call(bucket, resourceName)) return null;
        const value = bucket[resourceName];
        return typeof value === 'number' && !Number.isNaN(value) ? value : null;
    }

    _pricingLayerRows({ staticBase, globalOverride, companyOverride, effective, unitEffective, tariffMultipliers }: Record<string, Record<string, unknown> | null>) {
        const keys = new Set<string>();
        for (const catalog of [staticBase, globalOverride, companyOverride, effective, unitEffective]) {
            if (!catalog || typeof catalog !== 'object') continue;
            for (const [category, resources] of Object.entries(catalog)) {
                if (!resources || typeof resources !== 'object') continue;
                for (const resourceName of Object.keys(resources)) {
                    keys.add(`${category}\u0000${resourceName}`);
                }
            }
        }
        const rows: PricingLayerRow[] = [];
        for (const key of keys) {
            const [category = '', resourceName = ''] = key.split('\u0000');
            const row = {
                category,
                resource_name: resourceName,
                static_base: this._catalogValue(staticBase, category, resourceName),
                global_override: this._catalogValue(globalOverride, category, resourceName),
                company_override: this._catalogValue(companyOverride, category, resourceName),
                base_effective: this._catalogValue(effective, category, resourceName),
                tariff_multiplier: this._catalogValue(tariffMultipliers, category, resourceName),
                unit_effective: this._catalogValue(unitEffective, category, resourceName),
            };
            rows.push({
                ...row,
                source: this._priceSource(row, companyOverride, globalOverride),
            });
        }
        rows.sort((a, b) => `${a.category}:${a.resource_name}`.localeCompare(`${b.category}:${b.resource_name}`));
        return rows;
    }

    _buildCatalog(rows: readonly PriceRow[]) {
        const catalog: Record<string, Record<string, number>> = Object.create(null);
        for (const r of rows) {
            const cat = r.category.trim();
            const name = r.resource_name.trim();
            const price = Number(r.price);
            if (!cat || !name || !r.price.trim() || !Number.isFinite(price) || price < 0) {
                throw new Error(`invalid price for ${cat}:${name}`);
            }
            const bucket = catalog[cat] ??= Object.create(null);
            if (Object.hasOwn(bucket, name)) throw new Error(`duplicate price for ${cat}:${name}`);
            bucket[name] = price;
        }
        return catalog;
    }

    _renderPriceSource(source: string) {
        return html`<span class="source ${source}">${this.t(`platform_billing_page.price_source_${source}`)}</span>`;
    }

    _renderPricingLayerTable(rows: readonly PricingLayerRow[], showCompanyPricing: boolean) {
        if (rows.length === 0) {
            return html`<platform-empty-state icon="table" title=${this.t('platform_billing_page.empty')}></platform-empty-state>`;
        }
        return html`
            <div class="records-table-scroll">
                <table class="records-table rates">
                    <thead><tr>
                        <th>${this.t('platform_billing_page.price_col_category')}</th>
                        <th>${this.t('platform_billing_page.price_col_resource')}</th>
                        <th>${this.t('platform_billing_page.price_col_static_base')}</th>
                        <th>${this.t('platform_billing_page.price_col_global_override')}</th>
                        ${showCompanyPricing ? html`<th>${this.t('platform_billing_page.price_col_company_override')}</th>` : null}
                        <th>${this.t('platform_billing_page.price_col_base_effective')}</th>
                        ${showCompanyPricing ? html`<th>${this.t('platform_billing_page.price_col_tariff_multiplier')}</th>` : null}
                        ${showCompanyPricing ? html`<th>${this.t('platform_billing_page.price_col_final_unit')}</th>` : null}
                        <th>${this.t('platform_billing_page.price_col_source')}</th>
                    </tr></thead>
                    <tbody>
                        ${rows.map((r) => html`
                            <tr>
                                <td data-label=${this.t('platform_billing_page.price_col_category')}>${r.category}</td>
                                <td class="mono" data-label=${this.t('platform_billing_page.price_col_resource')}>${r.resource_name}</td>
                                <td data-label=${this.t('platform_billing_page.price_col_static_base')}>${this._formatNumber(r.static_base)}</td>
                                <td data-label=${this.t('platform_billing_page.price_col_global_override')}>${this._formatNumber(r.global_override)}</td>
                                ${showCompanyPricing ? html`<td data-label=${this.t('platform_billing_page.price_col_company_override')}>${this._formatNumber(r.company_override)}</td>` : null}
                                <td data-label=${this.t('platform_billing_page.price_col_base_effective')}>${this._formatNumber(r.base_effective)}</td>
                                ${showCompanyPricing ? html`<td data-label=${this.t('platform_billing_page.price_col_tariff_multiplier')}>${this._formatNumber(r.tariff_multiplier)}</td>` : null}
                                ${showCompanyPricing ? html`<td class=${r.unit_effective === null ? '' : 'unit-price'} data-label=${this.t('platform_billing_page.price_col_final_unit')}>${this._formatNumber(r.unit_effective)}</td>` : null}
                                <td data-label=${this.t('platform_billing_page.price_col_source')}>${this._renderPriceSource(r.source)}</td>
                            </tr>
                        `)}
                    </tbody>
                </table>
            </div>
        `;
    }

    _renderPricesEditor(rows: PriceRow[], onChange: (rows: PriceRow[]) => void) {
        return html`
            ${rows.length === 0 ? html`<platform-empty-state icon="table" title=${this.t('platform_billing_page.price_override_empty')}></platform-empty-state>` : html`
                <div class="records-table-scroll compact-table">
                    <table class="records-table">
                        <thead><tr>
                            <th>${this.t('platform_billing_page.price_col_category')}</th>
                            <th>${this.t('platform_billing_page.price_col_resource')}</th>
                            <th>${this.t('platform_billing_page.price_col_price')}</th>
                            <th>${this.t('platform_billing_page.col_actions')}</th>
                        </tr></thead>
                        <tbody>
                            ${rows.map((r, idx) => html`
                                <tr>
                                    <td data-label=${this.t('platform_billing_page.price_col_category')}>
                                        <platform-field
                                            type="string"
                                            mode="edit"
                                            label=""
                                            .value=${r.category}
                                            @change=${(e: CustomEvent) => {
                                                if (!e.detail || typeof e.detail.value !== 'string') {
                                                    throw new Error('billing prices: category expects detail.value string');
                                                }
                                                const row = rows[idx];
                                                if (row === undefined) {
                                                    throw new Error('billing prices: row missing');
                                                }
                                                row.category = e.detail.value;
                                                onChange([...rows]);
                                            }}
                                        ></platform-field>
                                    </td>
                                    <td data-label=${this.t('platform_billing_page.price_col_resource')}>
                                        <platform-field
                                            type="string"
                                            mode="edit"
                                            label=""
                                            .value=${r.resource_name}
                                            @change=${(e: CustomEvent) => {
                                                if (!e.detail || typeof e.detail.value !== 'string') {
                                                    throw new Error('billing prices: resource_name expects detail.value string');
                                                }
                                                const row = rows[idx];
                                                if (row === undefined) {
                                                    throw new Error('billing prices: row missing');
                                                }
                                                row.resource_name = e.detail.value;
                                                onChange([...rows]);
                                            }}
                                        ></platform-field>
                                    </td>
                                    <td data-label=${this.t('platform_billing_page.price_col_price')}>
                                        <platform-field
                                            type="number"
                                            mode="edit"
                                            label=""
                                            min="0"
                                            .value=${r.price === '' ? null : Number(r.price)}
                                            @change=${(e: CustomEvent) => {
                                                if (!e.detail || (e.detail.value !== null && typeof e.detail.value !== 'number')) {
                                                    throw new Error('billing prices: price expects numeric detail.value');
                                                }
                                                const row = rows[idx];
                                                if (row === undefined) {
                                                    throw new Error('billing prices: row missing');
                                                }
                                                row.price = e.detail.value === null ? '' : String(e.detail.value);
                                                onChange([...rows]);
                                            }}
                                        ></platform-field>
                                    </td>
                                    <td class="record-controls">
                                        <button class="btn btn-secondary" @click=${() => { rows.splice(idx, 1); onChange([...rows]); }}>
                                            <platform-icon name="trash" size="16"></platform-icon>
                                            ${this.t('platform_billing_page.price_remove_row')}
                                        </button>
                                    </td>
                                </tr>
                            `)}
                        </tbody>
                    </table>
                </div>
            `}
            <div class="actions">
                <button class="btn btn-secondary" @click=${() => onChange([...rows, { category: '', resource_name: '', price: '' }])}>
                    <platform-icon name="plus" size="16"></platform-icon>
                    ${this.t('platform_billing_page.price_add_row')}
                </button>
            </div>
        `;
    }

    private _companyResult(op: OpController) {
        const payload = op.state.lastRequest?.payload;
        return !op.busy && !op.error && isPlainRecord(payload) && payload.company_id === this._companyId
            && isPlainRecord(op.lastResult) ? op.lastResult : null;
    }

    private get _currentPrices() {
        const data = this._companyResult(this._companyPrices);
        return data?.company_id === this._companyId && nestedRecord(data, 'unit_effective') ? data : null;
    }

    private _pendingPriceSection(op: OpController) {
        return html`<section><platform-empty-state ?loading=${op.busy} icon="alert-triangle"
            title=${op.busy ? '' : this.t('platform_billing_page.unavailable')}></platform-empty-state></section>`;
    }

    override willUpdate(changed: PropertyValues<this>) {
        super.willUpdate(changed);
        if (this._tab !== 'prices_rules') return;
        const pricesData = this._pricesGlobal.lastResult;
        if (this._pricesDraft === null && !this._pricesGlobal.busy && isPlainRecord(pricesData)) {
            this._pricesDraft = this._flattenPrices(pricesData.storage_override);
        }
        const companyPrices = this._currentPrices;
        if (this._companyId && this._companyPricesDraft === null && companyPrices) {
            this._companyPricesDraft = this._flattenPrices(companyPrices.storage_override);
        }
        const rulesData = this._companyResult(this._rules);
        if (this._companyId && this._rulesDraft === null && isPlainRecord(rulesData) && rulesData.document) {
            this._rulesDraft = JSON.stringify(rulesData.document, null, 2);
        }
    }

    private async _savePrices() {
        const company = this._company;
        const rows = company ? this._companyPricesDraft : this._pricesDraft;
        if (this._saving || !rows || (company && !this._currentPrices)) return;
        let catalog;
        try {
            catalog = this._buildCatalog(rows);
        } catch {
            this.toast('platform_billing_page.price_invalid_row', { type: 'error' });
            return;
        }
        const message = company
            ? this.t('platform_billing_page.confirm_prices', { company: company.label, id: company.value })
            : this.t('platform_billing_page.confirm_global_prices');
        if (!(await platformConfirm(message, { confirmText: this.t('platform_billing_page.save_rates') }))
            || this._saving || company !== this._company || !this.isConnected) return;
        if (company) await this._companyPricesSave.run({ company_id: company.value, catalog });
        else await this._pricesGlobalSave.run({ catalog });
    }

    _renderEffectivePricesSection() {
        const pricesData = this._pricesGlobal.lastResult;
        const companyPrices = this._currentPrices;
        if (this._companyId && !companyPrices) return this._pendingPriceSection(this._companyPrices);
        if (!pricesData || this._pricesGlobal.busy) return this._pendingPriceSection(this._pricesGlobal);
        const showCompanyPricing = Boolean(this._companyId);
        const sourceData = showCompanyPricing ? companyPrices : pricesData;
        const staticBase = nestedRecord(sourceData, 'static_base');
        const effective = nestedRecord(sourceData, 'effective');
        const globalOverride = nestedRecord(pricesData, 'storage_override');
        const companyOverride = showCompanyPricing ? nestedRecord(companyPrices, 'storage_override') : null;
        const rows = this._pricingLayerRows({
            staticBase,
            globalOverride,
            companyOverride,
            effective,
            unitEffective: showCompanyPricing ? nestedRecord(companyPrices, 'unit_effective') : null,
            tariffMultipliers: showCompanyPricing ? nestedRecord(companyPrices, 'tariff_multipliers') : null,
        });
        return html`
            <section>
                <div class="section-head">
                    <div>
                        <div class="section-title">${this.t('platform_billing_page.price_effective_title')}</div>
                        <div class="section-subtitle">
                            ${showCompanyPricing
                                ? this.t('platform_billing_page.price_effective_company_layers_hint')
                                : this.t('platform_billing_page.price_effective_global_hint')}
                        </div>
                    </div>
                    <div class="badge-row">
                        <span class="source">${this.t('platform_billing_page.billing_readonly_catalog_rows', { count: rows.length })}</span>
                        ${showCompanyPricing ? html`
                            <span class="source">${this.t('platform_billing_page.price_tariff_badge', { tariff: this._planName(companyPrices?.tariff_plan) })}</span>
                        ` : null}
                    </div>
                </div>
                ${showCompanyPricing && typeof companyPrices?.managed_usd_multiplier === 'number' ? html`
                    <p class="source">${this.t('platform_billing_page.managed_usd_formula', {
                        multiplier: this._formatNumber(companyPrices.managed_usd_multiplier),
                    })}</p>
                ` : null}
                ${this._renderPricingLayerTable(rows, showCompanyPricing)}
            </section>
        `;
    }

    _renderPriceOverridesSection() {
        const company = this._company;
        const rows = company ? this._companyPricesDraft : this._pricesDraft;
        const source = company ? this._companyPrices : this._pricesGlobal;
        if (source.busy || source.error || !rows || (company && !this._currentPrices)) {
            return this._pendingPriceSection(source);
        }
        return html`<section class="rate-editor">
            <div class="section-head">
                <div>
                    <div class="section-title">${company
                        ? this.t('platform_billing_page.subsection_company_prices_title', { company: company.label })
                        : this.t('platform_billing_page.price_global_override_title')}</div>
                    <div class="section-subtitle">${company
                        ? this.t('platform_billing_page.hint_company_prices_scope')
                        : this.t('platform_billing_page.hint_prices_global_scope')}</div>
                </div>
            </div>
            ${this._renderPricesEditor(rows, (next: PriceRow[]) => {
                if (company) this._companyPricesDraft = next;
                else this._pricesDraft = next;
            })}
            <div class="actions">
                <button class="btn primary" ?disabled=${this._saving} @click=${this._savePrices}>
                    <platform-icon name="save" size="16"></platform-icon>
                    ${company ? this.t('platform_billing_page.save_company_override') : this.t('platform_billing_page.save_override')}
                </button>
            </div>
        </section>`;
    }

    _rulesDocFromDraft() {
        const draft = typeof this._rulesDraft === 'string' ? this._rulesDraft.trim() : '';
        if (!draft) return null;
        try {
            const doc = JSON.parse(draft);
            if (!doc || typeof doc !== 'object') return null;
            return doc;
        } catch (_err) {
            return null;
        }
    }

    _emptyRulesDoc(): BillingRulesDoc {
        return { version: 1, application_mode: 'first_win', rules: [] };
    }

    _cloneRulesDoc(): BillingRulesDoc {
        const parsed = this._rulesDocFromDraft();
        const source = isPlainRecord(parsed) ? parsed : this._emptyRulesDoc();
        const version = source.version;
        const applicationMode = source.application_mode;
        const doc: BillingRulesDoc = {
            version: version === undefined || version === null || version === '' || version === 0 ? 1 : version,
            application_mode: typeof applicationMode === 'string' && applicationMode.length > 0 ? applicationMode : 'first_win',
            rules: [],
        };
        const rules = source.rules;
        if (rules !== undefined && rules !== null) {
            if (!Array.isArray(rules)) throw new Error('billing-admin: rules must be a list');
            for (const item of rules) {
                if (!isPlainRecord(item)) throw new Error('billing-admin: rule must be an object');
                doc.rules.push(billingRule(item));
            }
        }
        for (const [key, field] of Object.entries(source)) {
            if (key === 'rules' || key === 'version' || key === 'application_mode') continue;
            doc[key] = field;
        }
        return doc;
    }

    _setRulesDoc(doc: BillingRulesDoc) {
        this._rulesDraft = JSON.stringify(doc, null, 2);
        this._rulesDraftError = '';
    }

    _updateRulesDoc(mutator: (doc: BillingRulesDoc) => void) {
        const doc = this._cloneRulesDoc();
        mutator(doc);
        this._setRulesDoc(doc);
    }

    _emptyRule() {
        return {
            rule_id: `rule_${Date.now().toString(36)}`,
            enabled: true,
            priority: 100,
            exclusive_group: null,
            resource_name: 'llm:*',
            usage_type: 'llm_request',
            quantity_from: 'const:1',
            match: {
                operation_name_prefix: '',
                attribute_equals: {},
                attribute_regex: {},
                attribute_keys_present: [],
            },
        };
    }

    _addRuleAndScroll() {
        const rule = this._emptyRule();
        this._pendingRuleScrollId = rule.rule_id;
        this._updateRulesDoc((draft: BillingRulesDoc) => {
            draft.rules.push(rule);
        });
        this.updateComplete.then(() => {
            requestAnimationFrame(() => this._scrollToPendingRule());
        });
    }

    _scrollToPendingRule() {
        const targetId = this._pendingRuleScrollId;
        this._pendingRuleScrollId = null;
        const cards: HTMLElement[] = [];
        for (const node of this.renderRoot.querySelectorAll('.rule-card')) {
            if (!(node instanceof HTMLElement)) {
                throw new Error('billing-admin: rule card must be an element');
            }
            cards.push(node);
        }
        if (cards.length === 0) return;
        const target = cards.find((card) => card.dataset.ruleId === targetId) || cards[cards.length - 1];
        if (!target) return;
        target.scrollIntoView({ behavior: 'smooth', block: 'center' });
        target.focus({ preventScroll: true });
    }

    _ensureRule(doc: BillingRulesDoc, idx: number): BillingRule {
        const rule = doc.rules[idx];
        if (rule === undefined) throw new Error('billing-admin: rule missing');
        rule.match = billingMatch(rule.match);
        return rule;
    }

    _setRuleField(idx: number, field: string, value: unknown) {
        this._updateRulesDoc((doc: BillingRulesDoc) => {
            const rule = this._ensureRule(doc, idx);
            rule[field] = value;
        });
    }

    _setRuleMatchField(idx: number, field: string, value: unknown) {
        this._updateRulesDoc((doc: BillingRulesDoc) => {
            const rule = this._ensureRule(doc, idx);
            if (typeof value === 'string' && value.trim().length === 0) {
                delete rule.match[field];
            } else {
                rule.match[field] = value;
            }
        });
    }

    _matchModeDraftKey(idx: number, rule: BillingRule, scope: string) {
        const rid = rule && typeof rule.rule_id === 'string' && rule.rule_id.length > 0
            ? rule.rule_id
            : String(idx);
        return `${idx}:${rid}:${scope}`;
    }

    _setMatchModeDraft(key: string, mode: string) {
        this._matchModeDraft = { ...this._matchModeDraft, [key]: mode };
    }

    _clearMatchModeDraft(key: string) {
        const next = { ...this._matchModeDraft };
        delete next[key];
        this._matchModeDraft = next;
    }

    _setRuleMatchMode(idx: number, scope: string, mode: string) {
        const fields = matchModeFields(scope);
        if (!fields) return;
        const doc = this._cloneRulesDoc();
        const rule = this._ensureRule(doc, idx);
        const key = this._matchModeDraftKey(idx, rule, scope);
        let previous = '';
        for (const field of fields) {
            if (typeof rule.match[field] === 'string' && rule.match[field].length > 0) {
                previous = rule.match[field];
            }
            delete rule.match[field];
        }
        const target = fields.find((field) => field.endsWith(mode));
        if (target && previous.length > 0) {
            rule.match[target] = previous;
        }
        this._setRulesDoc(doc);
        if (!target) {
            this._clearMatchModeDraft(key);
        } else if (previous.length > 0) {
            this._clearMatchModeDraft(key);
        } else {
            this._setMatchModeDraft(key, mode);
        }
    }

    _actualMatchMode(match: Record<string, unknown>, scope: string) {
        if (!match || typeof match !== 'object') return 'none';
        if (scope === 'operation') {
            if (typeof match.operation_name_regex === 'string' && match.operation_name_regex.length > 0) return 'regex';
            if (typeof match.operation_name_equals === 'string' && match.operation_name_equals.length > 0) return 'equals';
            if (typeof match.operation_name_prefix === 'string' && match.operation_name_prefix.length > 0) return 'prefix';
        }
        if (scope === 'service') {
            if (typeof match.service_name_regex === 'string' && match.service_name_regex.length > 0) return 'regex';
            if (typeof match.service_name_equals === 'string' && match.service_name_equals.length > 0) return 'equals';
        }
        if (scope === 'event') {
            if (typeof match.event_type_regex === 'string' && match.event_type_regex.length > 0) return 'regex';
            if (typeof match.event_type_equals === 'string' && match.event_type_equals.length > 0) return 'equals';
        }
        return 'none';
    }

    _matchMode(match: BillingMatch, scope: string, idx: number | null = null, rule: BillingRule | null = null) {
        const actual = this._actualMatchMode(match, scope);
        if (actual !== 'none') return actual;
        if (idx === null || rule === null) return 'none';
        const draft = this._matchModeDraft[this._matchModeDraftKey(idx, rule, scope)];
        return typeof draft === 'string' && draft.length > 0 ? draft : 'none';
    }

    _matchValue(match: Record<string, unknown>, scope: string) {
        if (!match || typeof match !== 'object') return '';
        if (scope === 'operation') {
            return firstText([match.operation_name_regex, match.operation_name_equals, match.operation_name_prefix]);
        }
        if (scope === 'service') {
            return firstText([match.service_name_regex, match.service_name_equals]);
        }
        if (scope === 'event') {
            return firstText([match.event_type_regex, match.event_type_equals]);
        }
        return '';
    }

    _setMatchValueByMode(idx: number, scope: string, value: unknown, modeHint: string | null = null) {
        const doc = this._cloneRulesDoc();
        const rule = this._ensureRule(doc, idx);
        const mode = modeHint || this._matchMode(rule.match, scope, idx, rule);
        const field = matchFieldName(scope, mode);
        if (!field) return;
        const key = this._matchModeDraftKey(idx, rule, scope);
        if (typeof value === 'string' && value.trim().length === 0) {
            delete rule.match[field];
            this._setRulesDoc(doc);
            this._setMatchModeDraft(key, mode);
            return;
        }
        rule.match[field] = value;
        this._setRulesDoc(doc);
        this._clearMatchModeDraft(key);
    }

    _quantityParts(quantityFrom: unknown) {
        const value = typeof quantityFrom === 'string' ? quantityFrom : '';
        if (value.startsWith('attr:')) return { mode: 'attr', value: value.slice(5) };
        if (value.startsWith('const:')) return { mode: 'const', value: value.slice(6) };
        return { mode: 'const', value: '1' };
    }

    _setQuantityMode(idx: number, mode: string) {
        const rule = this._cloneRulesDoc().rules[idx];
        const current = this._quantityParts(rule && rule.quantity_from);
        const nextValue = mode === 'attr'
            ? (current.mode === 'attr' ? current.value : 'platform.billing.quantity')
            : (current.mode === 'const' ? current.value : '1');
        this._setRuleField(idx, 'quantity_from', `${mode}:${nextValue}`);
    }

    _setQuantityValue(idx: number, value: unknown) {
        const rule = this._cloneRulesDoc().rules[idx];
        const current = this._quantityParts(rule && rule.quantity_from);
        this._setRuleField(idx, 'quantity_from', `${current.mode}:${value}`);
    }

    _jsonScalarInput(value: unknown) {
        if (typeof value === 'string') return value;
        return JSON.stringify(value);
    }

    _parseScalarInput(value: unknown) {
        const raw = typeof value === 'string' ? value : '';
        const trimmed = raw.trim();
        if (!trimmed) return '';
        try {
            return JSON.parse(trimmed);
        } catch (_err) {
            return raw;
        }
    }

    _mapEntries(map: unknown): Array<[string, unknown]> {
        if (!isPlainRecord(map)) return [];
        return Object.entries(map);
    }

    _setMapEntry(idx: number, mapName: string, entryIndex: number, key: string, value: unknown) {
        this._updateRulesDoc((doc: BillingRulesDoc) => {
            const rule = this._ensureRule(doc, idx);
            const entries = this._mapEntries(rule.match[mapName]);
            entries[entryIndex] = [key, value];
            rule.match[mapName] = Object.fromEntries(entries.filter(([k]) => typeof k === 'string' && k.length > 0));
        });
    }

    _addMapEntry(idx: number, mapName: string) {
        this._updateRulesDoc((doc: BillingRulesDoc) => {
            const rule = this._ensureRule(doc, idx);
            const current = rule.match[mapName];
            rule.match[mapName] = { ...(current && typeof current === 'object' ? current : {}), '': '' };
        });
    }

    _removeMapEntry(idx: number, mapName: string, entryIndex: number) {
        this._updateRulesDoc((doc: BillingRulesDoc) => {
            const rule = this._ensureRule(doc, idx);
            const entries = this._mapEntries(rule.match[mapName]);
            entries.splice(entryIndex, 1);
            rule.match[mapName] = Object.fromEntries(entries);
        });
    }

    _setPresentAttr(idx: number, entryIndex: number, value: unknown) {
        this._updateRulesDoc((doc: BillingRulesDoc) => {
            const rule = this._ensureRule(doc, idx);
            rule.match.attribute_keys_present[entryIndex] = value;
            rule.match.attribute_keys_present = rule.match.attribute_keys_present.filter((v: unknown) => typeof v === 'string' && v.length > 0);
        });
    }

    _addPresentAttr(idx: number) {
        this._updateRulesDoc((doc: BillingRulesDoc) => {
            const rule = this._ensureRule(doc, idx);
            rule.match.attribute_keys_present.push('');
        });
    }

    _removePresentAttr(idx: number, entryIndex: number) {
        this._updateRulesDoc((doc: BillingRulesDoc) => {
            const rule = this._ensureRule(doc, idx);
            rule.match.attribute_keys_present.splice(entryIndex, 1);
        });
    }

    _formatMatch(match: unknown) {
        if (!isPlainRecord(match)) return '';
        const parts: string[] = [];
        if (match.operation_name_equals) parts.push(`op=${match.operation_name_equals}`);
        if (match.operation_name_prefix) parts.push(`op^=${match.operation_name_prefix}`);
        if (match.operation_name_regex) parts.push(`op~=${match.operation_name_regex}`);
        if (match.service_name_equals) parts.push(`service=${match.service_name_equals}`);
        if (match.service_name_regex) parts.push(`service~=${match.service_name_regex}`);
        if (match.event_type_equals) parts.push(`event=${match.event_type_equals}`);
        if (match.event_type_regex) parts.push(`event~=${match.event_type_regex}`);
        const equals = match.attribute_equals;
        if (equals && typeof equals === 'object') {
            for (const [key, value] of Object.entries(equals)) {
                parts.push(`${key}=${String(value)}`);
            }
        }
        const regex = match.attribute_regex;
        if (regex && typeof regex === 'object') {
            for (const [key, value] of Object.entries(regex)) {
                parts.push(`${key}~=${String(value)}`);
            }
        }
        const present = Array.isArray(match.attribute_keys_present) ? match.attribute_keys_present : [];
        for (const key of present) {
            parts.push(`${key}:present`);
        }
        return parts.join(' · ');
    }

    _enumConfig(values: readonly string[] | readonly { value: string; label: string }[]) {
        return { values };
    }

    _ruleHint(key: string) {
        return this.t(`platform_billing_page.rule_hint_${key}`);
    }

    _numberOrNull(value: unknown) {
        const parsed = Number(value);
        return Number.isFinite(parsed) ? parsed : null;
    }

    _numberOrDefault(value: unknown, fallback: number) {
        const parsed = Number(value);
        return Number.isFinite(parsed) ? parsed : fallback;
    }

    _renderRulesSummary(doc: BillingRulesDoc) {
        const rules = doc && Array.isArray(doc.rules) ? doc.rules : [];
        if (rules.length === 0) {
            return html`<platform-empty-state icon="table" title=${this.t('platform_billing_page.empty')}></platform-empty-state>`;
        }
        return html`
            <div class="records-table-scroll">
                <table class="records-table">
                    <thead><tr>
                        <th>${this.t('platform_billing_page.rules_col_enabled')}</th>
                        <th>${this.t('platform_billing_page.rules_col_priority')}</th>
                        <th>${this.t('platform_billing_page.rules_col_rule')}</th>
                        <th>${this.t('platform_billing_page.rules_col_match')}</th>
                        <th>${this.t('platform_billing_page.rules_col_resource')}</th>
                        <th>${this.t('platform_billing_page.rules_col_quantity')}</th>
                    </tr></thead>
                    <tbody>
                        ${rules.map((rule) => html`
                            <tr>
                                <td data-label=${this.t('platform_billing_page.rules_col_enabled')}>${rule.enabled === false ? this.t('platform_billing_page.rules_disabled') : this.t('platform_billing_page.rules_enabled')}</td>
                                <td data-label=${this.t('platform_billing_page.rules_col_priority')}>${rule.priority}</td>
                                <td class="mono" data-label=${this.t('platform_billing_page.rules_col_rule')}>${rule.rule_id}</td>
                                <td class="mono" data-label=${this.t('platform_billing_page.rules_col_match')}>${this._formatMatch(rule.match)}</td>
                                <td class="mono" data-label=${this.t('platform_billing_page.rules_col_resource')}>${rule.resource_name}</td>
                                <td class="mono" data-label=${this.t('platform_billing_page.rules_col_quantity')}>${rule.quantity_from}</td>
                            </tr>
                        `)}
                    </tbody>
                </table>
            </div>
        `;
    }

    _renderMatchSelector(idx: number, rule: BillingRule, scope: string, labelKey: string) {
        const mode = this._matchMode(rule.match, scope, idx, rule);
        const values = scope === 'operation'
            ? [
                { value: 'none', label: this.t('platform_billing_page.rules_match_none'), icon: 'close' },
                { value: 'prefix', label: this.t('platform_billing_page.rules_match_prefix'), icon: 'chevron-right' },
                { value: 'equals', label: this.t('platform_billing_page.rules_match_equals'), icon: 'target' },
                { value: 'regex', label: this.t('platform_billing_page.rules_match_regex'), icon: 'code' },
            ]
            : [
                { value: 'none', label: this.t('platform_billing_page.rules_match_none'), icon: 'close' },
                { value: 'equals', label: this.t('platform_billing_page.rules_match_equals'), icon: 'target' },
                { value: 'regex', label: this.t('platform_billing_page.rules_match_regex'), icon: 'code' },
            ];
        const disabled = mode === 'none';
        return html`
            <platform-field-shell
                .label=${this.t(labelKey)}
                .hint=${this._ruleHint(`match_${scope}`)}
                density="dense"
                editable
            >
                <div class="match-combo-control">
                    <div class="match-mode-picker" role="group" aria-label=${this.t(labelKey)}>
                        ${values.map((item) => html`
                            <button
                                type="button"
                                class="match-mode-btn"
                                title=${item.label}
                                aria-label=${item.label}
                                aria-pressed=${mode === item.value ? 'true' : 'false'}
                                @click=${() => this._setRuleMatchMode(idx, scope, item.value)}
                            >
                                <platform-icon name=${item.icon} size="14"></platform-icon>
                            </button>
                        `)}
                    </div>
                    <platform-field
                        class="match-value-input"
                        type="string" mode="edit" pill-density="dense" pill-embed
                        aria-label=${this.t(labelKey)}
                        .value=${this._matchValue(rule.match, scope)}
                        placeholder=${disabled
                            ? this.t('platform_billing_page.rules_match_disabled_placeholder')
                            : this.t('platform_billing_page.rules_match_value_placeholder')}
                        ?disabled=${disabled}
                        @change=${(e: CustomEvent<{ value: string }>) => this._setMatchValueByMode(idx, scope, e.detail.value, mode)}
                    ></platform-field>
                </div>
            </platform-field-shell>
        `;
    }

    _renderAttributeMapEditor(idx: number, rule: BillingRule, mapName: string, titleKey: string, valueMode: string) {
        const entries = this._mapEntries(rule.match[mapName]);
        const isRegex = valueMode === 'regex';
        return html`
            <div class="rule-subsection">
                <div class="rule-subtitle">
                    <span>${this.t(titleKey)}</span>
                    <platform-help-hint
                        .text=${this._ruleHint(isRegex ? 'attr_regex_section' : 'attr_equals_section')}
                        .label=${this.t(titleKey)}
                        ?wide=${true}
                    ></platform-help-hint>
                </div>
                ${entries.length === 0 ? html`<div class="hint">${this.t('platform_billing_page.rules_no_attribute_rows')}</div>` : null}
                ${entries.map(([key, value], entryIdx) => html`
                    <div class="kv-editor-row">
                        <platform-field
                            type="string"
                            mode="edit"
                            pill-density="dense"
                            .label=${this.t('platform_billing_page.rules_attr_key_label')}
                            .hint=${this._ruleHint('attr_key')}
                            .placeholder=${this.t('platform_billing_page.rules_attr_key_placeholder')}
                            .suggestions=${BILLING_RULE_ATTR_SUGGESTIONS}
                            .value=${key}
                            @change=${(e: CustomEvent) => {
                                if (!e.detail || typeof e.detail.value !== 'string') {
                                    throw new Error('billing rule attribute: key expects detail.value string');
                                }
                                this._setMapEntry(idx, mapName, entryIdx, e.detail.value, value);
                            }}
                        ></platform-field>
                        <platform-field
                            type="string"
                            mode="edit"
                            pill-density="dense"
                            .label=${this.t('platform_billing_page.rules_attr_value_label')}
                            .hint=${this._ruleHint(isRegex ? 'attr_regex_value' : 'attr_equals_value')}
                            .placeholder=${valueMode === 'regex'
                                ? this.t('platform_billing_page.rules_attr_regex_placeholder')
                                : this.t('platform_billing_page.rules_attr_value_placeholder')}
                            .value=${valueMode === 'regex' ? String(value) : this._jsonScalarInput(value)}
                            @change=${(e: CustomEvent) => {
                                if (!e.detail || typeof e.detail.value !== 'string') {
                                    throw new Error('billing rule attribute: value expects detail.value string');
                                }
                                this._setMapEntry(
                                    idx,
                                    mapName,
                                    entryIdx,
                                    key,
                                    valueMode === 'regex' ? e.detail.value : this._parseScalarInput(e.detail.value),
                                );
                            }}
                        ></platform-field>
                        <button class="btn btn-secondary" @click=${() => this._removeMapEntry(idx, mapName, entryIdx)}>
                            <platform-icon name="trash" size="16"></platform-icon>
                            ${this.t('platform_billing_page.price_remove_row')}
                        </button>
                    </div>
                `)}
                <button class="btn btn-secondary" @click=${() => this._addMapEntry(idx, mapName)}>
                    <platform-icon name="plus" size="16"></platform-icon>
                    ${this.t('platform_billing_page.rules_add_attribute_row')}
                </button>
            </div>
        `;
    }

    _renderPresentAttributes(idx: number, rule: BillingRule) {
        const items = Array.isArray(rule.match.attribute_keys_present) ? rule.match.attribute_keys_present : [];
        return html`
            <div class="rule-subsection">
                <div class="rule-subtitle">
                    <span>${this.t('platform_billing_page.rules_attr_present_title')}</span>
                    <platform-help-hint
                        .text=${this._ruleHint('attr_present_section')}
                        .label=${this.t('platform_billing_page.rules_attr_present_title')}
                        ?wide=${true}
                    ></platform-help-hint>
                </div>
                ${items.length === 0 ? html`<div class="hint">${this.t('platform_billing_page.rules_no_attribute_rows')}</div>` : null}
                ${items.map((value: unknown, entryIdx: number) => html`
                    <div class="present-row">
                        <platform-field
                            type="string"
                            mode="edit"
                            pill-density="dense"
                            .label=${this.t('platform_billing_page.rules_attr_key_label')}
                            .hint=${this._ruleHint('attr_present_key')}
                            .placeholder=${this.t('platform_billing_page.rules_attr_key_placeholder')}
                            .suggestions=${BILLING_RULE_ATTR_SUGGESTIONS}
                            .value=${value}
                            @change=${(e: CustomEvent) => {
                                if (!e.detail || typeof e.detail.value !== 'string') {
                                    throw new Error('billing rule present attribute: key expects detail.value string');
                                }
                                this._setPresentAttr(idx, entryIdx, e.detail.value);
                            }}
                        ></platform-field>
                        <button class="btn btn-secondary" @click=${() => this._removePresentAttr(idx, entryIdx)}>
                            <platform-icon name="trash" size="16"></platform-icon>
                            ${this.t('platform_billing_page.price_remove_row')}
                        </button>
                    </div>
                `)}
                <button class="btn btn-secondary" @click=${() => this._addPresentAttr(idx)}>
                    <platform-icon name="plus" size="16"></platform-icon>
                    ${this.t('platform_billing_page.rules_add_attribute_row')}
                </button>
            </div>
        `;
    }

    _renderRuleCard(rule: BillingRule, idx: number) {
        const quantity = this._quantityParts(rule.quantity_from);
        const usageTypeValues = [
            'tool_call',
            'llm_request',
            'embedding_request',
            'rerank_request',
            'agent_execution',
            'flow_execution',
            'file_upload',
            'storage_usage',
        ];
        return html`
            <div class="rule-card" tabindex="-1" data-rule-id=${displayText(rule.rule_id)}>
                <div class="rule-card-head">
                    <div class="rule-title">
                        <span class="source">${idx + 1}</span>
                        <span class="mono">${rule.rule_id}</span>
                    </div>
                    <button class="btn btn-secondary" @click=${() => this._updateRulesDoc((doc: BillingRulesDoc) => { doc.rules.splice(idx, 1); })}>
                        <platform-icon name="trash" size="16"></platform-icon>
                        ${this.t('platform_billing_page.rules_remove_rule')}
                    </button>
                </div>
                <div class="rule-grid">
                    <platform-field
                        type="boolean"
                        mode="edit"
                        pill-density="dense"
                        .label=${this.t('platform_billing_page.rules_col_enabled')}
                        .hint=${this._ruleHint('enabled')}
                        .value=${rule.enabled !== false}
                        @change=${(e: CustomEvent) => this._setRuleField(idx, 'enabled', !!(e.detail && e.detail.value))}
                    ></platform-field>
                    <platform-field
                        type="string"
                        mode="edit"
                        pill-density="dense"
                        .label=${this.t('platform_billing_page.rules_col_rule')}
                        .hint=${this._ruleHint('rule_id')}
                        .value=${displayText(rule.rule_id)}
                        @change=${(e: CustomEvent) => {
                            if (!e.detail || typeof e.detail.value !== 'string') {
                                throw new Error('billing rule: rule_id expects detail.value string');
                            }
                            this._setRuleField(idx, 'rule_id', e.detail.value);
                        }}
                    ></platform-field>
                    <platform-field
                        type="integer"
                        mode="edit"
                        pill-density="dense"
                        .label=${this.t('platform_billing_page.rules_col_priority')}
                        .hint=${this._ruleHint('priority')}
                        .value=${this._numberOrDefault(rule.priority, 100)}
                        @change=${(e: CustomEvent) => {
                            const value = e.detail && typeof e.detail.value === 'number' ? e.detail.value : 100;
                            this._setRuleField(idx, 'priority', value);
                        }}
                    ></platform-field>
                    <platform-field
                        type="string"
                        mode="edit"
                        pill-density="dense"
                        .label=${this.t('platform_billing_page.rules_col_group')}
                        .hint=${this._ruleHint('exclusive_group')}
                        .value=${displayText(rule.exclusive_group)}
                        @change=${(e: CustomEvent) => {
                            if (!e.detail || typeof e.detail.value !== 'string') {
                                throw new Error('billing rule: exclusive_group expects detail.value string');
                            }
                            const trimmed = e.detail.value.trim();
                            this._setRuleField(idx, 'exclusive_group', trimmed.length > 0 ? e.detail.value : null);
                        }}
                    ></platform-field>
                    <platform-field
                        type="string"
                        mode="edit"
                        pill-density="dense"
                        .label=${this.t('platform_billing_page.rules_col_resource')}
                        .hint=${this._ruleHint('resource_name')}
                        .value=${displayText(rule.resource_name)}
                        @change=${(e: CustomEvent) => {
                            if (!e.detail || typeof e.detail.value !== 'string') {
                                throw new Error('billing rule: resource_name expects detail.value string');
                            }
                            this._setRuleField(idx, 'resource_name', e.detail.value);
                        }}
                    ></platform-field>
                    <platform-field
                        type="enum"
                        mode="edit"
                        pill-density="dense"
                        .label=${this.t('platform_billing_page.rules_col_usage_type')}
                        .hint=${this._ruleHint('usage_type')}
                        .value=${rule.usage_type || 'tool_call'}
                        .config=${this._enumConfig(usageTypeValues)}
                        @change=${(e: CustomEvent) => {
                            if (!e.detail || typeof e.detail.value !== 'string') {
                                throw new Error('billing rule: usage_type expects detail.value string');
                            }
                            if (e.detail.value.length === 0) {
                                return;
                            }
                            this._setRuleField(idx, 'usage_type', e.detail.value);
                        }}
                    ></platform-field>
                    <platform-field
                        type="enum"
                        mode="edit"
                        pill-density="dense"
                        .label=${this.t('platform_billing_page.rules_quantity_mode')}
                        .hint=${this._ruleHint('quantity_mode')}
                        .value=${quantity.mode}
                        .config=${this._enumConfig([
                            { value: 'const', label: this.t('platform_billing_page.rules_quantity_const') },
                            { value: 'attr', label: this.t('platform_billing_page.rules_quantity_attr') },
                        ])}
                        @change=${(e: CustomEvent) => {
                            if (!e.detail || typeof e.detail.value !== 'string') {
                                throw new Error('billing rule: quantity mode expects detail.value string');
                            }
                            if (e.detail.value !== 'const' && e.detail.value !== 'attr') {
                                return;
                            }
                            this._setQuantityMode(idx, e.detail.value);
                        }}
                    ></platform-field>
                    <platform-field
                        type=${quantity.mode === 'const' ? 'number' : 'string'}
                        mode="edit"
                        pill-density="dense"
                        .label=${this.t('platform_billing_page.rules_quantity_value')}
                        .hint=${this._ruleHint(quantity.mode === 'attr' ? 'quantity_attr_value' : 'quantity_const_value')}
                        .value=${quantity.mode === 'const' ? this._numberOrNull(quantity.value) : quantity.value}
                        .suggestions=${quantity.mode === 'attr' ? BILLING_RULE_ATTR_SUGGESTIONS : []}
                        @change=${(e: CustomEvent) => {
                            const raw = e.detail ? e.detail.value : null;
                            this._setQuantityValue(idx, raw === null ? '' : String(raw));
                        }}
                    ></platform-field>
                </div>
                <div class="match-grid">
                    ${this._renderMatchSelector(idx, rule, 'operation', 'platform_billing_page.rules_match_operation')}
                    ${this._renderMatchSelector(idx, rule, 'service', 'platform_billing_page.rules_match_service')}
                    ${this._renderMatchSelector(idx, rule, 'event', 'platform_billing_page.rules_match_event')}
                </div>
                ${this._renderAttributeMapEditor(idx, rule, 'attribute_equals', 'platform_billing_page.rules_attr_equals_title', 'value')}
                ${this._renderAttributeMapEditor(idx, rule, 'attribute_regex', 'platform_billing_page.rules_attr_regex_title', 'regex')}
                ${this._renderPresentAttributes(idx, rule)}
            </div>
        `;
    }

    _renderRulesBuilder(doc: BillingRulesDoc) {
        const rules = doc && Array.isArray(doc.rules) ? doc.rules : [];
        return html`
            <div class="rule-grid">
                <platform-field
                    type="integer"
                    mode="edit"
                    pill-density="dense"
                    .label=${this.t('platform_billing_page.rules_doc_version')}
                    .hint=${this._ruleHint('doc_version')}
                    .value=${this._numberOrDefault(doc.version, 1)}
                    @change=${(e: CustomEvent) => {
                        const value = e.detail && typeof e.detail.value === 'number' ? e.detail.value : 1;
                        this._updateRulesDoc((draft: BillingRulesDoc) => { draft.version = value; });
                    }}
                ></platform-field>
                <platform-field
                    type="enum"
                    mode="edit"
                    pill-density="dense"
                    .label=${this.t('platform_billing_page.rules_application_mode')}
                    .hint=${this._ruleHint('application_mode')}
                    .value=${doc.application_mode || 'first_win'}
                    .config=${this._enumConfig(['first_win', 'all_matching'])}
                    @change=${(e: CustomEvent) => {
                        if (!e.detail || typeof e.detail.value !== 'string') {
                            throw new Error('billing rules document: application_mode expects detail.value string');
                        }
                        if (e.detail.value !== 'first_win' && e.detail.value !== 'all_matching') {
                            return;
                        }
                        this._updateRulesDoc((draft: BillingRulesDoc) => { draft.application_mode = e.detail.value; });
                    }}
                ></platform-field>
            </div>
            <div class="actions">
                <button class="btn btn-secondary" @click=${() => this._addRuleAndScroll()}>
                    <platform-icon name="plus" size="16"></platform-icon>
                    ${this.t('platform_billing_page.rules_add_rule')}
                </button>
            </div>
            ${rules.length === 0
                ? html`<platform-empty-state icon="table" title=${this.t('platform_billing_page.empty')}></platform-empty-state>`
                : html`<div class="rule-list">${rules.map((rule, idx) => this._renderRuleCard(rule, idx))}</div>`}
        `;
    }

    async _saveRules() {
        const draft = typeof this._rulesDraft === 'string' ? this._rulesDraft : '';
        const text = draft.trim();
        if (!text) return;
        let document;
        try {
            document = JSON.parse(text);
        } catch (_err) {
            this._rulesDraftError = this.t('platform_billing_page.rules_parse_error');
            this.toast('platform_billing_page.rules_parse_error', { type: 'error' });
            return;
        }
        this._rulesDraftError = '';
        const company = this._company;
        if (!company || this._saving || !this._companyResult(this._rules)) return;
        if (await platformConfirm(this.t('platform_billing_page.confirm_rules', { company: company.label, id: company.value }))
            && company === this._company && !this._saving && this.isConnected) {
            await this._rulesSave.run({ company_id: company.value, document });
        }
    }

    async _loadRulesDefault() {
        const company = this._companyId;
        if (!(await platformConfirm(this.t('platform_billing_page.confirm_replace_rules_default'))) || company !== this._companyId) return;
        const result = await this._rulesDefault.run(null);
        if (company === this._companyId && isPlainRecord(result) && result.document) {
            this._rulesDraft = JSON.stringify(result.document, null, 2);
            this._rulesDraftError = '';
        }
    }

    _renderRulesSection() {
        if (!this._companyId) {
            return html`
                <section>
                    <div class="section-title">${this.t('platform_billing_page.section_settlement_rules')}</div>
                    <platform-empty-state icon="table" title=${this.t('platform_billing_page.billing_company_required')}></platform-empty-state>
                </section>
            `;
        }
        if (!this._companyResult(this._rules) || this._rulesDraft === null) return this._pendingPriceSection(this._rules);
        const parsedDoc = this._rulesDocFromDraft();
        const doc = parsedDoc || this._emptyRulesDoc();
        return html`
            <section>
                <div class="section-head">
                    <div>
                        <div class="section-title">${this.t('platform_billing_page.section_settlement_rules')}</div>
                        <div class="section-subtitle">${this.t('platform_billing_page.hint_settlement_company_scope')}</div>
                    </div>
                    ${doc && Array.isArray(doc.rules)
                        ? html`<span class="source">${this.t('platform_billing_page.rules_count', { count: doc.rules.length })}</span>`
                        : null}
                </div>
                ${parsedDoc ? this._renderRulesBuilder(doc) : html`
                    <platform-empty-state icon="table" title=${this.t('platform_billing_page.rules_parse_error')}></platform-empty-state>
                `}
                ${this._rulesDraftError ? html`<div class="rules-error">${this._rulesDraftError}</div>` : null}
                <details class="json-details">
                    <summary>${this.t('platform_billing_page.rules_json_title')}</summary>
                    <platform-json-editor
                        .value=${typeof this._rulesDraft === 'string' ? this._rulesDraft : ''}
                        .readonly=${false}
                        .minHeight=${360}
                        @change=${(e: CustomEvent) => {
                            if (!e.detail || typeof e.detail.value !== 'string') {
                                throw new Error('billing rules: json editor expects detail.value string');
                            }
                            this._rulesDraft = e.detail.value;
                            this._rulesDraftError = '';
                        }}
                    ></platform-json-editor>
                </details>
                <div class="actions">
                    <button class="btn primary" ?disabled=${this._saving} @click=${() => this._saveRules()}>
                        <platform-icon name="save" size="16"></platform-icon>
                        ${this.t('platform_billing_page.save_rules')}
                    </button>
                    <button class="btn btn-secondary" ?disabled=${this._rulesDefault.busy} @click=${() => this._loadRulesDefault()}>
                        <platform-icon name="import" size="16"></platform-icon>
                        ${this.t('platform_billing_page.rules_load_platform_default')}
                    </button>
                </div>
            </section>
        `;
    }

    _renderPricesRulesTab() {
        if (this._company ? this._companyPrices.error || this._rules.error : this._pricesGlobal.error) {
            return this._reloadSection('prices_rules');
        }
        return html`
            <div class="stack">
                ${this._renderEffectivePricesSection()}
                ${this._renderPriceOverridesSection()}
                ${this._renderRulesSection()}
            </div>
        `;
    }

    private _usageChoice(field: string, facet: string, labelKey: string, allKey: string) {
        const value = this._usageFilters[field];
        return this._facetField(facet, labelKey, allKey, value ? { value, label: value } : null,
            option => { this._usageFilters = { ...this._usageFilters, [field]: option?.value ?? '' }; });
    }

    _renderUsageTimeField(field: string, labelKey: string) {
        const value = displayText(this._usageFilters[field]);
        return html`
            <div class="field">
                <platform-field
                    type="datetime" @instant-validity=${this.times.onValidity}
                    mode="edit"
                    label=${this.t(labelKey)}
                    .value=${value.length > 0 ? value : null}
                    @change=${(e: CustomEvent) => {
                        if (!e.detail || (e.detail.value !== null && typeof e.detail.value !== 'string')) {
                            throw new Error('billing usage: time filter expects detail.value string');
                        }
                        this._usageFilters = { ...this._usageFilters, [field]: e.detail.value ?? '' };
                    }}
                ></platform-field>
            </div>
        `;
    }

    _usageSummary(items: Record<string, unknown>[]) {
        let quantity = 0;
        let cost = 0;
        const companies = new Set();
        for (const row of items) {
            if (typeof row.quantity === 'number') quantity += row.quantity;
            if (typeof row.cost === 'number') cost += row.cost;
            if (row.company_id) companies.add(row.company_id);
        }
        return { rows: items.length, quantity, cost, companies: companies.size };
    }

    _usagePayload(offset: number, limit: number) {
        const payload: Record<string, unknown> = { limit, offset };
        if (this._companyId) payload.company_id = this._companyId;
        for (const key of ['usage_type', 'resource_name', 'from_time', 'to_time']) {
            const value = this._usageFilters[key];
            if (typeof value === 'string' && value !== '') payload[key] = value;
        }
        return payload;
    }

    _clearUsageFilters() {
        this.times.reset();
        this._usageFilters = {};
        this._usage.run(this._usagePayload(0, this._usage.state.limit as number));
    }

    _renderUsageSummary(summary: Record<string, unknown>) {
        return html`
            <div class="summary-row">
                <div class="summary-item">
                    <span class="summary-value">${summary.rows}</span>
                    <span class="summary-label">${this.t('platform_billing_page.usage_summary_rows')}</span>
                </div>
                <div class="summary-item">
                    <span class="summary-value">${this._formatNumber(summary.cost)}</span>
                    <span class="summary-label">${this.t('platform_billing_page.usage_summary_cost')}</span>
                </div>
                <div class="summary-item">
                    <span class="summary-value">${this._formatNumber(summary.quantity)}</span>
                    <span class="summary-label">${this.t('platform_billing_page.usage_summary_quantity')}</span>
                </div>
                <div class="summary-item">
                    <span class="summary-value">${summary.companies}</span>
                    <span class="summary-label">${this.t('platform_billing_page.usage_summary_companies')}</span>
                </div>
            </div>
        `;
    }

    _renderUsageTab() {
        const offset = this._usage.state.offset as number;
        const limit = this._usage.state.limit as number;
        const usageItems = this._usage.state.items;
        if (!Array.isArray(usageItems)) {
            throw new Error('billing-admin: usage items must be an array');
        }
        const items = usageItems;
        const summary = this._usageSummary(items);
        return html`
            <section>
                <div class="section-head">
                    <div>
                        <div class="section-title">${this.t('platform_billing_page.section_usage')}</div>
                        <div class="section-subtitle">${this.t('platform_billing_page.usage_facet_hint')}</div>
                    </div>
                </div>
                <div class="filters">
                    ${this._usageChoice('usage_type', 'usage_types', 'platform_billing_page.filter_usage_type', 'platform_billing_page.all_types')}
                    ${this._usageChoice('resource_name', 'resource_names', 'platform_billing_page.filter_resource', 'platform_billing_page.all_resources')}
                    ${this._renderUsageTimeField('from_time', 'platform_billing_page.filter_from')}
                    ${this._renderUsageTimeField('to_time', 'platform_billing_page.filter_to')}
                </div>
                <div class="actions">
                    <button class="btn primary" ?disabled=${this._usage.busy || this.times.invalid}
                        @click=${() => this._usage.run(this._usagePayload(0, limit))}>
                        <platform-icon name="search" size="16"></platform-icon>
                        ${this.t('platform_billing_page.apply')}
                    </button>
                    <button class="btn btn-secondary" ?disabled=${this._usage.busy} @click=${() => this._clearUsageFilters()}>
                        <platform-icon name="close" size="16"></platform-icon>
                        ${this.t('platform_billing_page.usage_clear_filters')}
                    </button>
                </div>
            </section>

            <section>
                ${this._usage.error ? this._reloadSection('usage')
                    : !this._usage.busy && items.length ? this._renderUsageSummary(summary) : null}
                ${this._usage.error ? null : this._usage.busy
                    ? html`<platform-empty-state loading></platform-empty-state>`
                    : (items.length === 0
                        ? html`<platform-empty-state icon="table" title=${this.t('platform_billing_page.usage_empty')}></platform-empty-state>`
                        : html`
                            <div class="records-table-scroll">
                                <table class="records-table">
                                    <thead><tr>
                                        <th>${this.t('platform_billing_page.col_time')}</th>
                                        <th>${this.t('platform_billing_page.col_company')}</th>
                                        <th>${this.t('platform_billing_page.col_type')}</th>
                                        <th>${this.t('platform_billing_page.col_resource')}</th>
                                        <th>${this.t('platform_billing_page.col_quantity')}</th>
                                        <th>${this.t('platform_billing_page.col_unit_cost')}</th>
                                        <th>${this.t('platform_billing_page.col_cost')}</th>
                                        <th>${this.t('platform_billing_page.col_span')}</th>
                                        <th>${this.t('platform_billing_page.col_rule')}</th>
                                    </tr></thead>
                                    <tbody>
                                        ${items.map((r: Record<string, unknown>) => html`
                                            <tr>
                                                <td data-label=${this.t('platform_billing_page.col_time')}>${formatPlatformDateTime(r.timestamp, this.platformLocale)}</td>
                                                <td data-label=${this.t('platform_billing_page.col_company')}>
                                                    <div>${firstText([r.company_name, r.company_id])}</div>
                                                    <div class="hint">${displayText(r.company_id)}</div>
                                                </td>
                                                <td data-label=${this.t('platform_billing_page.col_type')}>${displayText(r.usage_type)}</td>
                                                <td class="mono" data-label=${this.t('platform_billing_page.col_resource')}>${displayText(r.resource_name)}</td>
                                                <td data-label=${this.t('platform_billing_page.col_quantity')}>${this._formatNumber(r.quantity)}</td>
                                                <td data-label=${this.t('platform_billing_page.col_unit_cost')}>${this._formatNumber(r.unit_cost)}</td>
                                                <td data-label=${this.t('platform_billing_page.col_cost')}>${this._formatNumber(r.cost)}</td>
                                                <td class="mono" data-label=${this.t('platform_billing_page.col_span')}>${typeof r.span_id === 'string' ? r.span_id.slice(0, 16) : ''}</td>
                                                <td class="mono" data-label=${this.t('platform_billing_page.col_rule')}>${displayText(r.rule_id)}</td>
                                            </tr>
                                        `)}
                                    </tbody>
                                </table>
                            </div>
                            <div class="actions">
                                <button class="btn btn-secondary" ?disabled=${offset === 0 || this._usage.busy || this.times.invalid}
                                    @click=${() => this._usage.run(this._usagePayload(Math.max(0, offset - limit), limit))}>
                                    <platform-icon name="chevron-left" size="16"></platform-icon>
                                    ${this.t('platform_billing_page.usage_prev')}
                                </button>
                                <span class="hint">
                                    ${this.t('platform_billing_page.usage_page_info', { from: offset + 1, to: offset + items.length })}
                                </span>
                                <button class="btn btn-secondary" ?disabled=${items.length < limit || this._usage.busy || this.times.invalid}
                                    @click=${() => this._usage.run(this._usagePayload(offset + limit, limit))}>
                                    ${this.t('platform_billing_page.usage_next')}
                                    <platform-icon name="chevron-right" size="16"></platform-icon>
                                </button>
                            </div>
                        `)}
            </section>
        `;
    }

    private _planName(plan: unknown) {
        return typeof plan === 'string' && plan ? this.t(`tariff_plans.${plan}.name`, null, 'billing') : '—';
    }

    private _formatNumber(value: unknown) {
        return formatBillingNumber(value, this.platformLocale);
    }

    override render(): TemplateResult {
        let content;
        if (this._tab === 'companies') content = this._renderCompaniesTab();
        else if (this._tab === 'prices_rules') content = this._renderPricesRulesTab();
        else if (this._tab === 'transactions') content = html`<frontend-payment-ledger .companyId=${this._companyId}></frontend-payment-ledger>`;
        else if (this._tab === 'usage') content = this._renderUsageTab();

        return html`
            <page-header
                title=${this.t('platform_billing_page.title')}
                subtitle=${this.t('platform_billing_page.subtitle')}
            ></page-header>
                ${this._renderTabs()}
                ${this._renderCompanyScope()}
                ${content}
        `;
    }
}

customElements.define('frontend-billing-admin-page', FrontendBillingAdminPage);
