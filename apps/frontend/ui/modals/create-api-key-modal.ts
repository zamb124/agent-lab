/**
 * Модалка создания API-ключа — открывается через `this.openModal(FrontendCreateApiKeyModal)`.
 *
 * Форма всегда требует явного подтверждения прав перед выпуском ключа.
 * После подтверждения команды модалка закрывается; секрет показывается на странице
 * (state.frontend.apiKeys.lastSecret) — это инвариант: поток данных идёт
 * через стейт, а не через локальные переменные модалки.
 */
import { responsiveColumns } from '@platform/lib/styles/shared/grid.styles.js';
import { html, css, nothing } from 'lit';
import { PlatformFormModal } from '@platform/lib/components/glass-form-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-price-chip.js';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues } from 'lit';
import type { ResourceController } from '@platform/lib/base/use-resource.js';

import { type RouterKeyPolicy, type RouterMethod, type RouterProjectCatalog } from '@platform/lib/events/wire/frontend.gen.js';
import { randomUuid } from '@platform/lib/utils/uuid.js';
import { formatPlatformDateTime } from '@platform/lib/utils/format-platform-date.js';
import { instantMilliseconds, utcFromMilliseconds } from '@platform/lib/utils/instant.js';
import { formatBillingRub } from '@platform/lib/utils/company-prices.js';
import { PROVIDER_SETTINGS_PATH } from '@platform/lib/components/llm/model-choice.js';
import { MAX_ROUTER_MODELS, limitInput, routerLimitWindow, routerOfferSearch, routerOfferTerms, validDailyAmount } from '../_helpers/router-key.js';

type SelectedOffer = { model: string; method: RouterMethod; offer_id: string; choice?: string };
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
            .router-form { display: grid; gap: var(--space-3); overflow-wrap: anywhere; container-type: inline-size; }
            .policy, .picker, .review { display: grid; min-width: 0; gap: var(--space-3); align-content: start; }
            .review { align-self: start; border: 1px solid var(--glass-border-medium); border-radius: var(--radius-md);
                background: color-mix(in srgb, var(--accent) 4%, transparent); padding: var(--space-4); }
            .review .form-hint { margin: 0; line-height: 1.45; }
            .review strong { font-size: var(--text-sm); }
            @container (min-width: 42rem) {
                .policy { grid-template-columns: minmax(0, 1fr) 16rem; gap: var(--space-5); }
            }
            .payment { display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; }
            .payment .form-hint { flex: 1 1 12rem; margin: 0; line-height: 1.45; }
            .key-terms { display: grid; ${responsiveColumns('auto-fit', 12, 'rem')} gap: var(--space-3); }
            .key-terms > * { min-width: 0; margin-block: 0; }
            .access { display: grid; gap: var(--space-2); min-width: 0; }
            .access header { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2);
                justify-content: space-between; color: var(--text-secondary); font-size: var(--text-sm); }
            @container (max-width: 22rem) {
                .access header strong { flex-basis: 100%; }
                .access header { row-gap: 0; }
            }
            .access strong { color: var(--text-primary); font-weight: var(--font-medium); }
            .offers { display: grid; grid-auto-rows: max-content; container-type: inline-size; max-height: 15rem; overflow: auto; border: 1px solid var(--glass-border-medium);
                border-radius: var(--radius-md); }
            .grant.btn { display: grid; height: auto; max-height: none; grid-template-columns: auto minmax(0, 1fr) auto;
                gap: var(--space-2); align-items: center; padding: var(--space-2) var(--space-3); width: 100%; min-width: 0; text-align: start;
                border-radius: 0; white-space: normal; overflow-wrap: anywhere; justify-content: flex-start; }
            .grant + .grant { border-top: 1px solid var(--glass-border-subtle); }
            .recipient { display: grid; min-width: 0; gap: var(--space-1); }
            .recipient .form-hint { margin: 0; line-height: 1.4; }
            .grant:focus-visible { outline-offset: -3px; }
            .grant .identity { min-width: 0; line-height: 1.35; }
            @container (max-width: 23rem) {
                .grant.btn { grid-template-columns: auto minmax(0, 1fr); row-gap: var(--space-1); }
                .grant .mark { grid-row: span 2; }
                .grant .method { grid-column: 2; justify-self: start; }
            }
            .grant small { display: block; color: var(--text-secondary); font-weight: normal; }
            .grant [data-recipient] { display: flex; gap: var(--space-1); font-variant-numeric: tabular-nums; color: var(--text-primary); }
            .grant [data-recipient] span { color: var(--text-secondary); }
            .grant .notice { font-weight: var(--font-medium); color: var(--text-primary); }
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
        copyFrom: { attribute: false },
        route: { attribute: false },
        _name: { state: true },
        _mode: { state: true },
        _project: { state: true },
        _selection: { state: true },
        _query: { state: true },
        _visible: { state: true },
        _selectedOnly: { state: true },
        _limit: { state: true },
        _days: { state: true },
        _scopes: { state: true },
    };
    declare route?: SelectedOffer & { project: string };
    declare copyFrom?: RouterKeyPolicy;
    declare preset?: 'memory' | RouterKeyPolicy['billing_mode'];
    declare _name: string;
    declare _mode: KeyMode;
    declare _project: string;
    declare _selection: SelectedOffer[];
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
        this._keys = this.useResource('frontend/api_keys');
    }
    // Keep both fields stable if the server commits before the transport times out.
    private readonly _issuanceId = randomUuid();
    private _expiresAt: RouterKeyPolicy['expires_at'] | undefined;
    private _keys: ResourceController;
    private readonly _catalog = this.useResource('frontend/router_project_models');


    private _applyPreset() {
        if (this.copyFrom) {
            this.preset = this.copyFrom.billing_mode;
            this._project = this.copyFrom.project_id;
            this._limit = limitInput(this.copyFrom.daily_limit_rub);
            this._expiresAt = this.copyFrom.expires_at;
        }
        if (this.preset === 'memory') {
            this._name = 'Memory';
            this._scopes = new Set(['networkle:read']);
        } else if (this.preset) {
            this._mode = this.preset;
            if (this.route) {
                this._project = this.route.project;
                this._selection = [this.route];
            }
            this._catalog.load();
        }
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        // Portal attachment can reconnect the element during the initial update.
        if (!this.hasUpdated) this._applyPreset();
        this.size = this._mode === 'platform' ? 'lg' : 'xl';
        this.title = this.t('api_key_modal.header_create');
        if (this.preset && this.preset !== 'memory') this.title += ' · ' + this.t('router_console.' + this.preset);
        const errors = this.validateForm();
        const feedback: Record<string, string> = {};
        for (const [field, error] of Object.entries(errors)) {
            if (this.formErrors[field] || field === 'limit'
                || (field === 'grants' && this._selection.length && !this._catalog.refreshing)) {
                feedback[field] = error;
            }
        }
        this.formErrors = feedback;
    }

    private _clearAccess() {
        this._selection = [];
        this._query = '';
        this._selectedOnly = false;
        this._visible = 20;
    }

    get _grants(): RouterKeyPolicy['grants'] {
        const grouped = new Map<string, RouterMethod[]>();
        for (const { model, method } of this._selection) {
            const group = grouped.get(model);
            if (group) group.push(method);
            else grouped.set(model, [method]);
        }
        return Object.fromEntries(grouped);
    }

    private _toggle(offer: SelectedOffer) {
        const previous = this._selection.find(item => item.model === offer.model && item.method === offer.method);
        const next = this._selection.filter(item => item !== previous);
        if (previous?.offer_id !== offer.offer_id) {
            const pins = this.copyFrom?.publications;
            const choice = pins && Object.hasOwn(pins, offer.model) ? pins[offer.model] : undefined;
            next.push(choice ? { ...offer, choice } : offer);
        }
        this._selection = next;
        if (!next.length) this._selectedOnly = false;
        this.isDirty = true;
    }

    private _outdated() {
        const offers = this._available();
        return this._selection.filter(({ model, method, offer_id, choice }) => !Object.hasOwn(offers, model)
            || !offers[model]?.some(item => item.method === method && item.offer_id === offer_id
                && (!choice || choice === item.publication?.publication_id
                    || item.publication?.choices?.some(pin => pin.choice_id === choice))));
    }

    override validateForm() {
        const errors: Record<string, string> = {};
        if (!this._name.trim()) errors.name = this.t('api_key_modal.err_name');
        if (this._mode === 'platform') {
            if (!this._scopes.size) errors.scopes = this.t('api_key_modal.err_scopes');
            return errors;
        }
        if (this.copyFrom && instantMilliseconds(this.copyFrom.expires_at) <= Date.now()) {
            errors.grants = this.t('api_key_modal.expired');
        }
        if (!this._projectChoices().includes(this._project)) {
            errors.project = this.t('api_key_modal.err_project');
        }
        if (!this._selection.length || Object.keys(this._grants).length > MAX_ROUTER_MODELS) {
            errors.grants = this.t('api_key_modal.err_grants');
        } else if (this._outdated().length) {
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
            const offers = this._available();
            const publications = this._selection.flatMap(({ model, offer_id, choice }) => {
                const selected = offers[model]?.find(item => item.offer_id === offer_id);
                return selected?.publication ? [[model, choice ?? selected.publication.publication_id] as const] : [];
            });
            const policy: RouterKeyPolicy = {
                billing_mode: this._mode, project_id: this._project,
                grants: this._grants,
                ...(publications.length ? { publications: Object.fromEntries(publications) } : {}),
                expires_at: this._expiresAt ??= utcFromMilliseconds(Date.now() + Number(this._days) * 86_400_000),
                ...(this._mode === 'managed' && this._limit ? { daily_limit_rub: this._limit.replace(',', '.') } : {}),
            };
            const result = await this._keys.createAndWait({
                name, scopes: ['router:invoke'], router_policy: policy,
                router_issuance_id: this._issuanceId,
                router_offers: this._selection.map(item => item.offer_id),
            });
            if (result === null) {
                this._catalog.load();
                return;
            }
        }
        this.closeAfterSave();
    }

    _setScope(scopeId: string, enabled: boolean) {
        const next = new Set(this._scopes);
        if (enabled) next.add(scopeId); else next.delete(scopeId);
        this._scopes = next;
        this.isDirty = true;
    }

    private _available(): RouterProjectCatalog['byok'] {
        const mode = this._mode;
        if (mode === 'platform' || this._catalog.error || this._catalog.loading || this._catalog.refreshing) return {};
        const catalog = this._catalog.items.find(row => row.project_id === this._project)?.[mode] ?? {};
        if (!this.copyFrom) return catalog;
        const available: RouterProjectCatalog['byok'] = Object.create(null);
        for (const [model, grants] of Object.entries(this.copyFrom.grants)) {
            if (!Object.hasOwn(catalog, model)) continue;
            const { publications } = this.copyFrom;
            const approved = publications && Object.hasOwn(publications, model) ? publications[model] : undefined;
            const offers = catalog[model]?.filter(item => grants.includes(item.method)
                && (item.publication?.publication_id === approved
                    || item.publication?.choices?.some(pin => pin.choice_id === approved)));
            if (offers?.length) available[model] = offers;
        }
        return available;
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
        const available = this._available();
        const offers = Object.entries(available);
        const missing = this.copyFrom ? Object.entries(this.copyFrom.grants).flatMap(([model, methods]) =>
            methods.filter(method => !available[model]?.some(item => item.method === method))
                .map(method => html`<div>${model} · ${method}</div>`)) : [];
        const unavailable = missing.length ? html`<div role="status" class="form-hint" data-unavailable>
            ${this.t('api_key_modal.copy_missing')}${missing}
        </div>` : nothing;
        if (!offers.length) return html`<div class="form-hint" data-state="no-models" role="status">
            ${unavailable}
            ${this.t('api_key_modal.catalog_missing')}
            <a href=${PROVIDER_SETTINGS_PATH} target="_blank" rel="noopener">${this.t('router_console.connections')}</a>
            <platform-button variant="ghost" @click=${() => this._catalog.load()}>${this.t('router_limits.refresh')}</platform-button>
        </div>`;
        const matches = routerOfferSearch(this._query);
        const selected = new Map(this._selection.map(item => [item.offer_id, item.choice]));
        const outdated = this._outdated();
        const rows = offers.flatMap(([model, methods]) => methods
            .filter(item => !this._selectedOnly || selected.has(item.offer_id))
            .filter(item => matches(model, item.method, item.provider_label, item.provider,
                item.publication?.version ?? '', ...item.publication?.providers ?? [],
                ...item.publication?.choices?.map(choice => choice.connection_label ?? '') ?? []))
            .map(item => ({ model, ...item })));
        const count = this._selection.length;
        return html`<section class="access">
            ${unavailable}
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
            ${outdated.length ? html`<div role="alert" data-state="offers-changed">
                ${this.t('api_key_modal.changed')}
                ${outdated.map(item => html`<div><strong>${item.model}</strong> · ${item.method}</div>`)}
                <platform-button variant="secondary" @click=${() => {
                    this._selection = this._selection.filter(item => !outdated.includes(item));
                    this._selectedOnly = false;
                    this._query = '';
                    this.isDirty = true;
                }}>${this.t('api_key_modal.remove_changed')}</platform-button>
            </div>` : nothing}
            <div class="offers">
                ${rows.slice(0, this._visible).map(offer => {
                    const { model, method, provider_label, offer_id } = offer;
                    const chosen = selected.has(offer_id);
                    return html`<button class="btn btn-ghost grant" type="button"
                        data-model=${model} data-method=${method} aria-pressed=${String(chosen)}
                        @click=${() => this._toggle({ model, method, offer_id })}>
                        <span class="mark" aria-hidden="true">${chosen ? html`<platform-icon name="check" size="16"></platform-icon>` : nothing}</span>
                        <span class="identity">
                            <strong>${model}</strong>
                            ${offer.publication ? nothing : html`<small>${provider_label}</small>`}
                            ${routerOfferTerms(this, this.platformLocale, offer, false, selected.get(offer_id))}
                        </span>
                        <span class="method">${method}</span>
                    </button>`;
                })}
                ${!rows.length ? html`<div role="status">${this.t('api_key_modal.no_matches')}</div>` : nothing}
                ${rows.length > this._visible ? html`<platform-button variant="ghost" @click=${() => { this._visible += 20; }}>
                    ${this.t('api_key_modal.more')}</platform-button>` : nothing}
            </div>
            ${outdated.length ? nothing : this.renderFieldError('grants')}
        </section>`;
    }

    private _recipients() {
        const offers = this._available();
        return this._selection.map(item => {
            const publication = offers[item.model]?.find(row => row.offer_id === item.offer_id)?.publication;
            if (!publication?.choices?.length) return nothing;
            const values = [
                { value: publication.publication_id, label: this.t('api_key_modal.any_provider') },
                ...publication.choices.map(({ choice_id, provider, connection_label }) => ({
                    value: choice_id, label: connection_label ? provider + ' · ' + connection_label : provider,
                })),
            ];
            const choice = item.choice ?? publication.publication_id;
            const active = values.find(row => row.value === choice);
            if (!active) return nothing;
            const pin = publication.choices.find(row => row.choice_id === choice);
            return html`<div class="recipient">
                ${this.copyFrom ? html`<strong>${item.model} · ${active.label}</strong>`
                    : html`<platform-field type="enum" mode="edit" data-recipient-model=${item.model}
                        .label=${this.t('api_key_modal.route_for', { model: item.model })}
                        .value=${choice} .config=${{ values, allowBlank: false }}
                        @change=${(event: CustomEvent<{ value: string }>) => {
                            const next = event.detail.value;
                            if (!values.some(row => row.value === next)) return;
                            this._selection = this._selection.map(row => row === item ? { ...row, choice: next } : row);
                            this.isDirty = true;
                        }}></platform-field>`}
                <div class="form-hint">${pin?.connection_label ? this.t('api_key_modal.only_connection')
                    : pin ? this.t('api_key_modal.only_provider') : this.t('api_key_modal.provider_priority')}</div>
            </div>`;
        });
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
        </div>`;
    }

    private _projectHint() {
        if (this._catalog.error || this._catalog.loading || this._catalog.refreshing) return nothing;
        const project = this._catalog.items.find(row => row.project_id === this._project)?.budget;
        if (!project) return nothing;
        const remaining = this._mode === 'byok' ? project.byok_remaining : project.managed.remaining_rub;
        if (remaining === null) return html`<div class="form-hint" role="status">${this.t('api_key_modal.no_project_limit')}</div>`;
        const total = this._mode === 'byok' ? project.byok_daily_requests : project.managed_daily_limit_rub;
        const money = (amount: string | number | null) => formatBillingRub(amount, this.platformLocale);
        return html`<div class="form-hint" role="status">
            ${this.t('router_limits.' + this._mode + '_left')} · ${this._mode === 'byok' ? remaining
                : money(remaining)} / ${this._mode === 'byok' ? total : money(total)}
            ${this._mode === 'managed' && Number(project.managed.held_rub) > 0 ? html`
                · ${this.t('api_keys_page.held')} ${money(project.managed.held_rub)}` : nothing}
            <br>${routerLimitWindow(this, this.platformLocale, project)}
        </div>`;
    }

    private _routerFields() {
        return html`
            <div class="payment">
                <platform-price-chip action="model" .modelRoute=${this._mode}></platform-price-chip>
                <span class="form-hint">${this.t('api_key_modal.' + this._mode + '_hint')}</span>
            </div>
            <div class="policy">
                <div class="picker form-grid">
                    ${this.copyFrom ? html`<strong>${this.t('api_key_modal.project')} · ${this._project}</strong>
                        <div class="form-hint">${this.t('api_key_modal.copy_hint')}</div>`
                        : this._projectChoices().length ? this._field('project', this._project) : nothing}
                    ${this._access()}
                    ${this._recipients()}
                </div>
                <aside class="review form-grid">
                    <strong>${this.t('api_key_modal.review')}</strong>
                    ${this._projectHint()}
                    ${this.copyFrom ? html`
                        <div data-copy-expiry>${this.t('api_key_modal.expires')} ·
                            ${formatPlatformDateTime(this.copyFrom.expires_at, this.platformLocale)}</div>
                        ${this._mode === 'managed' ? html`<div>${this.t('api_key_modal.limit')} ·
                            ${this._limit || this.t('api_key_modal.limit_placeholder')}</div>` : nothing}
                        <div class="form-hint">${this.t('api_key_modal.chosen')} · ${this._selection.length}
                            ${this._selection.map(item => html`<div>${item.model} · ${item.method}</div>`)}</div>
                    ` : html`<platform-field type="enum" mode="edit" data-field="days"
                        .label=${this.t('api_key_modal.duration')} .value=${this._days}
                        .config=${{ values: ['7', '30', '60', '90'] }}
                        @change=${(e: CustomEvent<{ value: string }>) => {
                            if (this._days !== e.detail.value) this._expiresAt = undefined;
                            this._days = e.detail.value;
                            this.isDirty = true;
                        }}></platform-field>
                    ${this._mode === 'managed' ? this._field('limit', this._limit) : nothing}`}
                </aside>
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
                                if (this._mode === 'platform' && e.detail.value !== 'platform') this._catalog.load();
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
