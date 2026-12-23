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
import type {CSSResultGroup, PropertyDeclarations, PropertyValues} from 'lit';
import type { ResourceController } from '@platform/lib/base/use-resource.js';

import { RouterMethodValues, type RouterKeyPolicy, type RouterMethod } from '@platform/lib/events/wire/frontend.gen.js';
import { utcFromMilliseconds } from '@platform/lib/utils/instant.js';
import { formatPlatformCurrencyRub } from '@platform/lib/utils/format-platform-number.js';
import { routerMethods, validDailyAmount } from '../_helpers/router-key.js';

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
            .router-form { display: grid; gap: var(--space-4); overflow-wrap: anywhere; }
            .key-terms { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 12rem), 1fr)); gap: var(--space-3); }
            .key-terms > * { min-width: 0; }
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
        _models: { state: true },
        _methods: { state: true },
        _limit: { state: true },
        _days: { state: true },
        _scopes: { state: true },
    };
    declare route?: { project: string; model: string; method: RouterMethod };
    declare preset?: 'memory' | RouterKeyPolicy['billing_mode'];
    declare _name: string;
    declare _mode: KeyMode;
    declare _project: string;
    declare _models: string;
    declare _methods: RouterMethod[];
    declare _limit: string;
    declare _days: string;
    declare _scopes: Set<string>;

    constructor() {
        super();
        this._name = '';
        this._mode = 'platform';
        this._project = '';
        this._models = '';
        this._methods = [];
        this._limit = '';
        this._days = '30';
        this._scopes = new Set();
        this.size = 'md';
        this._keys = this.useResource('frontend/api_keys');
    }
    private _keys: ResourceController;
    private readonly _catalog = this.useResource('frontend/router_project_models');
    private readonly _projects = this.useResource('frontend/router_project_limits');


    override connectedCallback(): void {
        super.connectedCallback();
        if (this.hasUpdated) return;
        if (this.preset === 'memory') {
            this._name = 'Memory';
            this._scopes = new Set(['networkle:read']);
        } else if (this.preset) {
            this._mode = this.preset;
            if (this.route) {
                this._project = this.route.project;
                this._models = this.route.model;
                this._methods = [this.route.method];
            }
            this._loadProjects();
        }
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        this.title = this.t('api_key_modal.header_create');
        if (this.preset && this.preset !== 'memory') this.title += ' · ' + this.t('router_console.' + this.preset);
        if (Object.keys(this.formErrors).length) this.formErrors = this.validateForm();
    }

    private _modelIds(): string[] {
        if (this.route && this._models === this.route.model) return [this.route.model];
        return [...new Set(this._models.split(/[,\s]+/).filter(Boolean))];
    }

    override validateForm() {
        const errors: Record<string, string> = {};
        if (!this._name.trim()) errors.name = this.t('api_key_modal.err_name');
        if (this._mode === 'platform') {
            if (!this._scopes.size) errors.scopes = this.t('api_key_modal.err_scopes');
            return errors;
        }
        if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(this._project.trim())) {
            errors.project = this.t('api_key_modal.err_project');
        }
        const models = this._modelIds();
        if (!models.length || models.length > 256 || models.some(m => m.includes('*') || [...m].length > 255)) {
            errors.models = this.t('api_key_modal.err_models');
        }
        if (!this._methods.length) errors.methods = this.t('api_key_modal.err_methods');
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
                billing_mode: this._mode, project_id: this._project.trim(),
                models: this._modelIds(), methods: this._methods,
                expires_at: utcFromMilliseconds(Date.now() + Number(this._days) * 86_400_000),
                ...(this._mode === 'managed' && this._limit ? { daily_limit_rub: this._limit.replace(',', '.') } : {}),
            };
            if (await this._keys.createAndWait({ name, scopes: ['router:invoke'], router_policy: policy }) === null) return;
            this._projects.load();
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

    private _available(): Record<string, RouterMethod[]> {
        if (this._mode === 'platform' || this._catalog.error || this._catalog.loading || this._catalog.refreshing) return {};
        const models = this._catalog.items.find(row => row.project_id === this._project.trim())?.[this._mode];
        return Object.fromEntries(Object.entries(models ?? {}).map(([id, offers]) => [id, offers.map(offer => offer.method)]));
    }

    private _suggestions(field: string, value: string) {
        if (field === 'project') {
            const projects = new Set<string>();
            const mode = this._mode;
            if (mode !== 'platform' && !this._catalog.error && !this._catalog.loading && !this._catalog.refreshing) {
                for (const row of this._catalog.items) if (Object.keys(row[mode]).length) projects.add(row.project_id);
            }
            if (!this._projects.error) for (const row of this._projects.items) projects.add(row.project_id);
            return [...projects].filter(id => id.includes(value.trim()));
        }
        if (field !== 'models') return [];
        const tokens = value.split(/[,\s]+/);
        const query = tokens.pop()?.toLowerCase() ?? '';
        const chosen = new Set(tokens.filter(Boolean));
        return Object.entries(this._available())
            .filter(([id]) => !chosen.has(id) && id.toLowerCase().includes(query))
            .map(([id, methods]) => ({ value: [...chosen, id].join(', '), label: methods.join(' · ') }));
    }

    private _modelHint() {
        if (this._catalog.error) return html`<div role="alert">${this.t('api_key_modal.catalog_failed')}</div>`;
        if (!this._project.trim()) return nothing;
        if (this._catalog.loading || this._catalog.refreshing) {
            return html`<div class="form-hint" role="status">${this.t('api_key_modal.catalog_loading')}</div>`;
        }
        const available = this._available();
        const ids = this._modelIds();
        if (!Object.keys(available).length || ids.some(id => !Object.hasOwn(available, id))) {
            return html`<div class="form-hint" role="status">${this.t('api_key_modal.catalog_missing')}</div>`;
        }
        if (!ids.length) return nothing;
        return html`<div class="form-hint" role="status" data-model-methods>
            ${this.t('api_key_modal.catalog_methods')}
            ${ids.map(id => html`<div><strong>${id}</strong> · ${available[id]?.join(' · ')}</div>`)}
        </div>`;
    }

    private _field(field: 'project' | 'models' | 'limit', value: string) {
        return html`<div class="form-group">
            <platform-field type="string" mode="edit" data-field=${field}
                .suggestions=${this._suggestions(field, value)}
                .label=${this.t('api_key_modal.' + field)}
                .placeholder=${this.t('api_key_modal.' + field + '_placeholder')}
                .value=${value} .error=${this.fieldError(field)}
                @focusout=${() => {
                    if (field === 'models') this._models = this._modelIds().join(', ');
                }}
                @change=${(e: CustomEvent<{ value: string }>) => {
                    if (field === 'project') this._project = e.detail.value;
                    if (field === 'models') this._models = e.detail.value;
                    if (field === 'limit') this._limit = e.detail.value.trim();
                    this.isDirty = true;
                }}></platform-field>
            ${field === 'project' ? this._projectHint() : field === 'models' ? this._modelHint() : nothing}
        </div>`;
    }

    private _projectHint() {
        if (this._projects.error) return html`<div role="alert">${this.t('router_limits.load_failed')}</div>`;
        const project = this._projects.items.find(row => row.project_id === this._project.trim());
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
            ${this._field('project', this._project)}
            ${this._field('models', this._models)}
            <div class="form-group">
                <platform-field type="array" mode="edit" data-field="methods"
                    .label=${this.t('api_key_modal.methods')}
                    .placeholder=${this.t('api_key_modal.add_method')}
                    .config=${{ allowed_values: RouterMethodValues }} .value=${this._methods}
                    .error=${this.fieldError('methods')}
                    @change=${(e: CustomEvent<{ value: unknown }>) => {
                        this._methods = routerMethods(e.detail.value);
                        this.isDirty = true;
                    }}></platform-field>
            </div>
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
                            this._mode = e.detail.value;
                            this.isDirty = true;
                        }}></platform-field>
                </div>`}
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
            disabled: !this._name.trim() || (this._mode === 'platform' && !this._scopes.size),
        };
    }
}

customElements.define('frontend-create-api-key-modal', FrontendCreateApiKeyModal);
registerModalKind(FrontendCreateApiKeyModal.modalKind, 'frontend-create-api-key-modal');
