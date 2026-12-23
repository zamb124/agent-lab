/**
 * Модалка создания API-ключа — открывается через `this.openModal(FrontendCreateApiKeyModal)`.
 *
 * Форма всегда требует явного подтверждения прав перед выпуском ключа.
 * После подтверждения команды модалка закрывается; секрет показывается на странице
 * (state.frontend.apiKeys.lastSecret) — это инвариант: поток данных идёт
 * через стейт, а не через локальные переменные модалки.
 */
import { html, css, nothing } from 'lit';
import { PlatformFormModal } from '@platform/lib/components/glass-form-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import '@platform/lib/components/fields/platform-field.js';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues } from 'lit';
import type { ResourceController } from '@platform/lib/base/use-resource.js';

import { type RouterKeyPolicy, type RouterMethod, type RouterProjectCatalog } from '@platform/lib/events/wire/frontend.gen.js';
import { utcFromMilliseconds } from '@platform/lib/utils/instant.js';
import { formatPlatformCurrencyRub } from '@platform/lib/utils/format-platform-number.js';
import { PROVIDER_SETTINGS_PATH } from '@platform/lib/components/llm/model-choice.js';
import { routerOfferSearch, validDailyAmount } from '../_helpers/router-key.js';

type KeyMode = 'platform' | RouterKeyPolicy['billing_mode'];

const SCOPE_DEFS = Object.freeze([
    { id: 'agents:read',  name_key: 'api_key_modal.scope_agents_read_name',  desc_key: 'api_key_modal.scope_agents_read_desc' },
    { id: 'agents:write', name_key: 'api_key_modal.scope_agents_write_name', desc_key: 'api_key_modal.scope_agents_write_desc' },
    { id: 'networkle:read',     name_key: 'api_key_modal.scope_networkle_read_name',     desc_key: 'api_key_modal.scope_networkle_read_desc' },
    { id: 'networkle:write',    name_key: 'api_key_modal.scope_networkle_write_name',    desc_key: 'api_key_modal.scope_networkle_write_desc' },
    { id: 'rag:read',     name_key: 'api_key_modal.scope_rag_read_name',     desc_key: 'api_key_modal.scope_rag_read_desc' },
    { id: 'rag:write',    name_key: 'api_key_modal.scope_rag_write_name',    desc_key: 'api_key_modal.scope_rag_write_desc' },
    { id: 'billing:read', name_key: 'api_key_modal.scope_billing_read_name', desc_key: 'api_key_modal.scope_billing_read_desc' },
]);

export class FrontendCreateApiKeyModal extends PlatformFormModal {
    static modalKind = 'frontend.api_key_create';

    static override styles: CSSResultGroup = [
        PlatformFormModal.styles,
        css`
            .router-form { display: grid; gap: var(--space-3); overflow-wrap: anywhere; }
            .key-terms { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 12rem), 1fr)); gap: var(--space-3); }
            .key-terms > * { min-width: 0; margin-block: 0; }
            .access { display: grid; gap: var(--space-2); min-width: 0; }
            .access header, .grant { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2); }
            .access header { justify-content: space-between; color: var(--text-secondary); font-size: var(--text-sm); }
            .access strong { color: var(--text-primary); font-weight: var(--font-medium); }
            .offers { display: grid; max-height: 15rem; overflow: auto; border: 1px solid var(--glass-border-medium);
                border-radius: var(--radius-md); }
            .grant.btn { padding: var(--space-2) var(--space-3); width: 100%; min-width: 0; text-align: start;
                border-radius: 0; white-space: normal; overflow-wrap: anywhere; justify-content: flex-start; }
            .grant + .grant { border-top: 1px solid var(--glass-border-subtle); }
            .grant:focus-visible { outline-offset: -3px; }
            .grant .identity { flex: 1 1 8rem; min-width: 0; }
            .grant small { display: block; color: var(--text-secondary); font-weight: normal; }
            .grant .method { color: var(--text-secondary); font-size: var(--text-xs); }
            .grant .mark { display: grid; place-items: center; width: 1.25rem; height: 1.25rem;
                border-radius: var(--radius-sm); border: 1px solid var(--glass-border-strong); }
            .grant[aria-pressed=true] { background: color-mix(in srgb, var(--accent) 8%, transparent); }
            .grant[aria-pressed=true] .mark { background: var(--platform-btn-primary-bg); color: var(--platform-btn-primary-text); }
            .grant[aria-pressed=true] .method { color: var(--text-primary); }
            .offers [role=status] { padding: var(--space-3); }
            .scopes-list { display: flex; flex-direction: column; gap: var(--space-3); }
        `,
    ];

    static override properties: PropertyDeclarations = {
        ...PlatformFormModal.properties,
        preset: { attribute: false },
        route: { attribute: false },
        _name: { state: true },
        _mode: { state: true },
        _project: { state: true },
        _grants: { state: true },
        _query: { state: true },
        _visible: { state: true },
        _selectedOnly: { state: true },
        _limit: { state: true },
        _days: { state: true },
        _scopes: { state: true },
    };
    declare route?: { project: string; model: string; method: RouterMethod };
    declare preset?: 'memory' | RouterKeyPolicy['billing_mode'];
    declare _name: string;
    declare _mode: KeyMode;
    declare _project: string;
    declare _grants: RouterKeyPolicy['grants'];
    declare _query: string;
    declare _visible: number;
    declare _selectedOnly: boolean;
    declare _limit: string;
    declare _days: string;
    declare _scopes: Set<string>;

    constructor() {
        super();
        this._name = '';
        this._mode = 'platform';
        this._project = '';
        this._clearAccess();
        this._limit = '';
        this._days = '30';
        this._scopes = new Set();
        this.size = 'lg';
        this._keys = this.useResource('frontend/api_keys');
    }
    private _keys: ResourceController;
    private readonly _catalog = this.useResource('frontend/router_project_models');
    private readonly _projects = this.useResource('frontend/router_project_limits');


    private _applyPreset() {
        if (this.preset === 'memory') {
            this._name = 'Memory';
            this._scopes = new Set(['networkle:read']);
        } else if (this.preset) {
            this._mode = this.preset;
            if (this.route) {
                this._project = this.route.project;
                this._grants = { [this.route.model]: [this.route.method] };
            }
            this._loadProjects();
        }
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        // Portal attachment can reconnect the element during the initial update.
        if (!this.hasUpdated) this._applyPreset();
        this.title = this.t('api_key_modal.header_create');
        if (this.preset && this.preset !== 'memory') this.title += ' · ' + this.t('router_console.' + this.preset);
        const errors = this.validateForm();
        const feedback: Record<string, string> = {};
        for (const [field, error] of Object.entries(errors)) {
            if (this.formErrors[field] || field === 'limit'
                || (field === 'grants' && Object.keys(this._grants).length && !this._catalog.refreshing)) {
                feedback[field] = error;
            }
        }
        this.formErrors = feedback;
    }

    private _clearAccess() {
        this._grants = {};
        this._query = '';
        this._selectedOnly = false;
        this._visible = 20;
    }

    private _toggle(model: string, method: RouterMethod) {
        const next = new Map(Object.entries(this._grants));
        const selected = new Set(next.get(model));
        if (selected.has(method)) selected.delete(method);
        else selected.add(method);
        if (selected.size) next.set(model, [...selected]);
        else next.delete(model);
        this._grants = Object.fromEntries(next);
        if (!next.size) this._selectedOnly = false;
        this.isDirty = true;
    }

    override validateForm() {
        const errors: Record<string, string> = {};
        if (!this._name.trim()) errors.name = this.t('api_key_modal.err_name');
        if (this._mode === 'platform') {
            if (!this._scopes.size) errors.scopes = this.t('api_key_modal.err_scopes');
            return errors;
        }
        if (!this._projectChoices().includes(this._project)) {
            errors.project = this.t('api_key_modal.err_project');
        }
        const selected = Object.entries(this._grants);
        const offers = this._available();
        if (!selected.length || selected.length > 256) {
            errors.grants = this.t('api_key_modal.err_grants');
        } else if (selected.some(([model, methods]) => !Object.hasOwn(offers, model)
            || methods.some(method => !offers[model]?.some(item => item.method === method)))) {
            errors.grants = this.t('api_key_modal.changed');
        }
        if (this._mode === 'managed' && this._limit && !validDailyAmount(this._limit)) {
            errors.limit = this.t('api_key_modal.err_limit');
        }
        return errors;
    }

    override async handleSubmit() {
        const name = this._name.trim();
        if (this._mode === 'platform') {
            if (await this._keys.createAndWait({ name, scopes: Array.from(this._scopes) }) === null) return;
        } else {
            const policy: RouterKeyPolicy = {
                billing_mode: this._mode, project_id: this._project,
                grants: this._grants,
                expires_at: utcFromMilliseconds(Date.now() + Number(this._days) * 86_400_000),
                ...(this._mode === 'managed' && this._limit ? { daily_limit_rub: this._limit.replace(',', '.') } : {}),
            };
            if (await this._keys.createAndWait({ name, scopes: ['router:invoke'], router_policy: policy }) === null) return;
        }
        this.closeAfterSave();
    }

    _setScope(scopeId: string, enabled: boolean) {
        const next = new Set(this._scopes);
        if (enabled) next.add(scopeId); else next.delete(scopeId);
        this._scopes = next;
        this.isDirty = true;
    }

    private _loadProjects() {
        this._projects.load();
        this._catalog.load();
    }

    private _available(): RouterProjectCatalog['byok'] {
        const mode = this._mode;
        if (mode === 'platform' || this._catalog.error || this._catalog.loading || this._catalog.refreshing) return {};
        return this._catalog.items.find(row => row.project_id === this._project)?.[mode] ?? {};
    }

    private _projectChoices() {
        const mode = this._mode;
        if (mode === 'platform' || this._catalog.error || this._catalog.loading || this._catalog.refreshing) return [];
        return this._catalog.items.filter(row => Object.keys(row[mode]).length).map(row => row.project_id);
    }

    private _access() {
        if (this._catalog.error) return html`<div role="alert">
            ${this.t('api_key_modal.catalog_failed')}
            <platform-button variant="ghost" @click=${() => this._catalog.load()}>${this.t('api_key_modal.retry')}</platform-button>
        </div>`;
        if (this._catalog.loading || this._catalog.refreshing) {
            return html`<div class="form-hint" role="status">${this.t('api_key_modal.catalog_loading')}</div>`;
        }
        if (!this._project && this._projectChoices().length) return nothing;
        const offers = Object.entries(this._available());
        if (!offers.length) return html`<div class="form-hint" data-state="no-models" role="status">
            ${this.t('api_key_modal.catalog_missing')}
            <a href=${PROVIDER_SETTINGS_PATH} target="_blank" rel="noopener">${this.t('router_console.connections')}</a>
            <platform-button variant="ghost" @click=${() => this._catalog.load()}>${this.t('router_limits.refresh')}</platform-button>
        </div>`;
        const matches = routerOfferSearch(this._query);
        const selected = (model: string, method: RouterMethod) =>
            Object.hasOwn(this._grants, model) && this._grants[model]?.includes(method);
        const rows = offers.flatMap(([model, methods]) => methods
            .filter(item => !this._selectedOnly || selected(model, item.method))
            .filter(item => matches(model, item.method, item.provider_label, item.provider))
            .map(item => ({ model, ...item })));
        const count = Object.values(this._grants).reduce((total, permissions) => total + permissions.length, 0);
        return html`<section class="access">
            <header>
                <strong>${this.t('api_key_modal.grants')}</strong>
                <button class="btn btn-ghost sm" type="button" data-selected-only
                    aria-pressed=${String(this._selectedOnly)} ?disabled=${!count}
                    @click=${() => {
                        this._selectedOnly = !this._selectedOnly;
                        this._query = '';
                        this._visible = 20;
                    }}>${this._selectedOnly ? this.t('api_key_modal.all') : this.t('api_key_modal.chosen') + ' · ' + count}</button>
                ${count ? html`<platform-button density="compact" variant="ghost"
                    @click=${() => { this._clearAccess(); this.isDirty = true; }}>${this.t('api_key_modal.clear')}</platform-button>` : nothing}
            </header>
            ${this._query || offers.length > 1 || offers.some(([, methods]) => methods.length > 5) ? html`
                <platform-field data-field="grant-search" type="string" input-type="search" mode="edit"
                .placeholder=${this.t('api_key_modal.search')} .value=${this._query}
                @change=${(event: CustomEvent<{ value: string }>) => {
                    this._query = event.detail.value;
                    this._visible = 20;
                }}></platform-field>` : nothing}
            <div class="offers">
                ${rows.slice(0, this._visible).map(({ model, method, provider_label }) => {
                    const chosen = selected(model, method);
                    return html`<button class="btn btn-ghost grant" type="button"
                        data-model=${model} data-method=${method} aria-pressed=${String(chosen)}
                        @click=${() => this._toggle(model, method)}>
                        <span class="mark" aria-hidden="true">${chosen ? html`<platform-icon name="check" size="16"></platform-icon>` : nothing}</span>
                        <span class="identity"><strong>${model}</strong><small>${provider_label}</small></span>
                        <span class="method">${method}</span>
                    </button>`;
                })}
                ${!rows.length ? html`<div role="status">${this.t('api_key_modal.no_matches')}</div>` : nothing}
                ${rows.length > this._visible ? html`<platform-button variant="ghost" @click=${() => { this._visible += 20; }}>
                    ${this.t('api_key_modal.more')}</platform-button>` : nothing}
            </div>
            ${this.renderFieldError('grants')}
        </section>`;
    }

    private _field(field: 'project' | 'limit', value: string) {
        return html`<div class="form-group">
            <platform-field type=${field === 'project' ? 'enum' : 'string'} mode="edit" data-field=${field}
                .config=${field === 'project' ? { values: this._projectChoices() } : undefined}
                .label=${this.t('api_key_modal.' + field)}
                .placeholder=${this.t('api_key_modal.' + field + '_placeholder')}
                .value=${value} .error=${this.fieldError(field)}
                @change=${(e: CustomEvent<{ value: string }>) => {
                    if (field === 'project') {
                        if (this._project !== e.detail.value) {
                            this._clearAccess();
                            this._limit = '';
                        }
                        this._project = e.detail.value;
                    }
                    if (field === 'limit') this._limit = e.detail.value.trim();
                    this.isDirty = true;
                }}></platform-field>
            ${field === 'project' ? this._projectHint() : nothing}
        </div>`;
    }

    private _projectHint() {
        if (this._projects.error) return html`<div role="alert">${this.t('router_limits.load_failed')}</div>`;
        const project = this._projects.items.find(row => row.project_id === this._project);
        if (!project) return nothing;
        const remaining = this._mode === 'byok' ? project.byok_remaining : project.managed.remaining_rub;
        if (remaining === null) return nothing;
        return html`<div class="form-hint" role="status">
            ${this.t('router_limits.' + this._mode + '_left')} · ${this._mode === 'byok' ? remaining
                : formatPlatformCurrencyRub(Number(remaining), this.platformLocale, { maximumFractionDigits: 12 })}
            <br>${this.t('router_limits.shared')}
        </div>`;
    }

    private _routerFields() {
        return html`
            <div class="form-hint">${this.t('api_key_modal.' + this._mode + '_hint')}</div>
            ${this._projectChoices().length ? this._field('project', this._project) : nothing}
            ${this._access()}
            <div class="key-terms">
                <platform-field type="enum" mode="edit" data-field="days"
                    .label=${this.t('api_key_modal.duration')} .value=${this._days}
                    .config=${{ values: ['7', '30', '60', '90'] }}
                    @change=${(e: CustomEvent<{ value: string }>) => {
                        this._days = e.detail.value;
                        this.isDirty = true;
                    }}></platform-field>
                ${this._mode === 'managed' ? this._field('limit', this._limit) : nothing}
            </div>
        `;
    }

    override renderBody() {
        return html`
            <form class=${this._mode === 'platform' ? '' : 'form-grid router-form'} @submit=${this._onSubmit}>
                <div class="key-terms">
                    <div class="form-group">
                        <platform-field
                            type="string"
                            mode="edit"
                            label=${this.t('api_key_modal.label_name')}
                            placeholder=${this.t('api_key_modal.placeholder_name')}
                            .value=${this._name}
                            .error=${this.fieldError('name')}
                            @change=${(e: CustomEvent) => {
                                if (!e.detail || typeof e.detail.value !== 'string') {
                                    throw new Error('api-key-create: name expects detail.value string');
                                }
                                this._name = e.detail.value;
                                this.isDirty = true;
                            }}
                        ></platform-field>
                    </div>
                    ${this.preset ? nothing : html`<div class="form-group">
                        <platform-field type="enum" mode="edit" data-field="mode"
                            .label=${this.t('api_key_modal.mode')} .value=${this._mode}
                            .config=${{ values: ['platform', 'byok', 'managed'].map(value => ({
                                value, label: this.t('api_key_modal.' + value),
                            })) }}
                            @change=${(e: CustomEvent<{ value: KeyMode }>) => {
                                if (this._mode === 'platform' && e.detail.value !== 'platform') this._loadProjects();
                                if (this._mode !== e.detail.value) {
                                    this._clearAccess();
                                    this._project = '';
                                    this._limit = '';
                                }
                                this._mode = e.detail.value;
                                this.isDirty = true;
                            }}></platform-field>
                    </div>`}
                </div>
                ${this._mode !== 'platform' ? this._routerFields() : html`<div class="form-group">
                    <label class="form-label">${this.t('api_key_modal.label_scopes')}</label>
                    <div class="scopes-list">
                        ${SCOPE_DEFS.map((s) => html`
                            <platform-field
                                type="boolean"
                                mode="edit"
                                .label=${this.t(s.name_key)}
                                .hint=${this.t(s.desc_key)}
                                .value=${this._scopes.has(s.id)}
                                @change=${(e: CustomEvent) => {
                                    if (typeof e.detail?.value !== 'boolean') {
                                        throw new Error('api-key-create: scope toggle expects detail.value boolean');
                                    }
                                    this._setScope(s.id, e.detail.value);
                                }}
                            ></platform-field>
                        `)}
                    </div>
                    ${this.renderFieldError('scopes')}
                </div>`}
            </form>
        `;
    }

    protected override footerSubmit() {
        return {
            label: this.t('api_key_modal.submit'),
            disabled: Object.keys(this.validateForm()).length > 0,
        };
    }
}

customElements.define('frontend-create-api-key-modal', FrontendCreateApiKeyModal);
registerModalKind(FrontendCreateApiKeyModal.modalKind, 'frontend-create-api-key-modal');
