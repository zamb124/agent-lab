import { css, html, nothing, type CSSResultGroup } from 'lit';
import { keyed } from 'lit/directives/keyed.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type { AIProviderNetwork, ProviderEgress } from '@platform/lib/events/wire/frontend.gen.js';

const routes = ['direct', 'direct_then_proxy', 'proxy_then_direct', 'proxy'] as const;
const paths = {
    direct: ['globe'], direct_then_proxy: ['globe', 'server'],
    proxy_then_direct: ['server', 'globe'], proxy: ['server'],
};

function isMode(value: unknown): value is ProviderEgress {
    return value === 'blocked' || routes.some(route => route === value);
}

function isRow(row: unknown): row is AIProviderNetwork {
    return isPlainRecord(row) && typeof row.provider === 'string' && typeof row.label === 'string'
        && isMode(row.active) && (row.override === null || isMode(row.override)) && isMode(row.inherited)
        && Array.isArray(row.choices) && row.choices.every(isMode);
}

export function providerNetwork(value: unknown) {
    if (!isPlainRecord(value) || typeof value.system !== 'boolean' || typeof value.proxy_configured !== 'boolean'
        || !Array.isArray(value.providers) || !value.providers.every(isRow)) return null;
    return { system: value.system, proxyConfigured: value.proxy_configured, providers: value.providers };
}

export interface NetworkEdit {
    row: AIProviderNetwork;
    mode: ProviderEgress | null;
}

export interface NetworkFeedback extends NetworkEdit {
    phase: 'saving' | 'saved' | 'error';
}

function name(row: AIProviderNetwork) {
    return row.provider.startsWith('custom:') ? row.label + ' · ' + row.provider : row.label;
}

export class ProviderNetwork extends PlatformElement {
    static override properties = {
        network: { attribute: false }, provider: { attribute: false }, feedback: { attribute: false },
        selected: { attribute: false }, connectedProviders: { attribute: false }, _query: { state: true },
    };
    declare network: ReturnType<typeof providerNetwork>;
    declare provider: string | null;
    declare feedback: NetworkFeedback | null;
    declare selected: string | undefined;
    declare connectedProviders: ReadonlySet<string>;
    declare _query: string | undefined;

    static override styles: CSSResultGroup = [PlatformElement.styles, css`
        :host { display: block; min-width: 0; container-type: inline-size; margin-block: var(--space-4); }
        header, .toolbar, .path, .icons, .actions, .status {
            display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap;
        }
        header, .toolbar, .path { justify-content: space-between; }
        h3, h4, p { margin: 0; }
        h3, h4 { font-size: var(--text-lg); font-weight: var(--font-semibold); }
        p, .status, .scope, .helper { font-size: var(--text-sm); color: var(--text-secondary); }
        .scope { gap: var(--space-1); display: inline-flex; align-items: center; font-weight: var(--font-medium); }
        .workspace {
            display: grid; grid-template-columns: minmax(0, 1fr);
            border: 1px solid var(--glass-border-medium); border-radius: var(--radius-lg);
            margin-top: var(--space-3); background: var(--glass-tint-subtle);
        }
        .workspace.with-list { grid-template-columns: minmax(16rem, 27%) minmax(0, 1fr); min-height: 20rem; }
        .entry small[data-connected] { color: var(--success); }
        details { border-top: 1px solid var(--glass-border-medium); }
        summary {
            display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2); cursor: pointer;
            font-size: var(--text-sm); font-weight: var(--font-medium); list-style: none;
            min-height: var(--control-min-tap-target); padding-top: var(--space-1);
        }
        summary::-webkit-details-marker { display: none; }
        summary:hover { color: var(--accent); }
        summary .mode { margin-inline-start: auto; font-weight: var(--font-normal); color: var(--text-secondary); }
        summary .mode.blocked { color: var(--error); }
        details > summary::after { margin-inline-start: var(--space-1); }
        .options { display: grid; gap: var(--space-3); padding-top: var(--space-2); }
        .options .scope { font-size: var(--text-xs); }
        .editor { grid-template-rows: auto 1fr auto; }
        .editor > slot { min-width: 0; }
        .directory { display: flex; flex-direction: column; min-width: 0; min-height: 0; contain: size; padding: var(--space-3);
            gap: var(--space-2); border-inline-end: 1px solid var(--glass-border-subtle); }
        .results { overflow: auto; overscroll-behavior: contain; flex: 1; min-height: 0; scrollbar-width: thin; }
        .results .entry {
            display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: var(--space-2); align-items: center;
            width: 100%; height: auto; text-align: start; white-space: normal; font-size: var(--text-ui);
            font-weight: var(--font-medium); padding: var(--space-2) var(--space-3);
            min-height: var(--control-min-tap-target); border-radius: var(--radius-md);
        }
        .entry span, h4, .status, [role=alert] { overflow-wrap: anywhere; }
        .entry small { display: block; color: var(--text-secondary); font-size: var(--text-xs); font-weight: var(--font-normal); }
        .entry[aria-current=true] { color: var(--accent); background: var(--accent-subtle); }
        .entry:focus-visible { outline-offset: -3px; }
        .entry .identity {
            display: grid; place-items: center; width: 2rem; height: 2rem; border-radius: var(--radius-md);
            color: var(--text-secondary); background: var(--glass-tint-medium); font-size: var(--text-xs);
        }
        .entry[aria-current=true] .identity { color: var(--text-on-accent); background: var(--accent); }
        .empty { padding: var(--space-3); }
        .editor { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--space-3); padding: var(--space-4) var(--space-5) var(--space-2); min-width: 0; }
        .intro { display: grid; gap: var(--space-2); }
        .compact { display: none; }
        .grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-3); }
        .grid .route {
            display: flex; flex-direction: column; align-items: stretch; justify-content: flex-start;
            text-align: start; white-space: normal; gap: var(--space-1); min-width: 0;
            min-height: var(--control-min-tap-target); height: auto;
            padding: var(--space-3) var(--space-4); border-radius: var(--radius-md);
            border: 1px solid var(--glass-border-medium); background: var(--glass-solid-subtle);
            font-size: var(--text-ui); font-weight: var(--font-semibold); line-height: var(--leading-normal);
        }
        .grid .route[aria-pressed=true] {
            color: var(--accent); background: color-mix(in srgb, var(--accent) 8%, transparent);
            border-color: var(--accent);
        }
        .grid .route:disabled { opacity: 1; color: var(--text-secondary); background: transparent; border-style: dashed; cursor: not-allowed; }
        .grid .route:enabled:hover { border-color: var(--accent); }
        .grid[aria-busy=true] .route { opacity: 0.78; cursor: progress; }
        .grid .route[data-pending] { border-color: var(--accent); border-style: dashed; }
        .path { margin-bottom: var(--space-1); }
        .icons { gap: var(--space-1); }
        .mark { width: 1rem; height: 1rem; border-radius: 50%; display: grid; place-items: center; border: 1px solid var(--control-border); }
        [aria-pressed=true] .mark { background: var(--accent); color: var(--text-on-accent); border-color: transparent; }
        .helper { font-weight: var(--font-normal); }
        .toolbar { min-height: var(--control-min-tap-target); border-top: 1px solid var(--glass-border-subtle); padding-top: var(--space-2); }
        .status strong { color: var(--text-primary); }
        .status .success { color: var(--success); }
        .actions { margin-inline-start: auto; gap: var(--space-1); }
        .actions .btn, [role=alert] .btn { white-space: normal; height: auto; min-height: var(--control-min-tap-target); padding-inline: var(--space-2); font-size: var(--text-sm); }
        .notice, [role=alert] {
            display: flex; align-items: center; gap: var(--space-2); border-radius: var(--radius-md);
            background: var(--glass-tint-medium); padding: var(--space-2) var(--space-3); font-size: var(--text-sm);
        }
        [role=alert] { flex-wrap: wrap; color: var(--error); background: var(--error-bg); border: 1px solid var(--error-border); }
        [role=alert] span { flex: 1 1 12rem; }
        [role=alert] .btn { margin-inline-start: auto; }
        @container (max-width: 52rem) {
            .directory { display: none; }
            .compact { display: block; }
            .with-list h4 { display: none; }
            .workspace.with-list { grid-template-columns: minmax(0, 1fr); }
            .editor { padding: var(--space-3); }
        }
        @container (max-width: 34rem) {
            .workspace { border: none; background: transparent; }
            .editor { padding: 0; }
            .grid { gap: var(--space-2); }
            .helper { display: none; }
            .grid .route { padding: var(--space-3); gap: var(--space-2); font-size: var(--text-sm); }
            .toolbar { gap: var(--space-1); min-height: 0; border: 0; padding: 0; }
            .actions:has([data-action=reset]) { margin-inline-start: 0; justify-content: space-between; width: 100%; }
            .actions .btn:only-child { margin-inline-start: auto; }
        }
        @container (max-width: 18rem) {
            .grid { grid-template-columns: minmax(0, 1fr); }
            .grid .route { flex-direction: row-reverse; align-items: center; justify-content: space-between; padding: var(--space-2); }
            .icons { display: none; }
        }
    `];

    private get _current() {
        const rows = this.network?.providers ?? [];
        const key = this.provider ?? this.selected;
        return rows.find(row => row.provider === key) ?? (this.provider ? undefined : rows[0]);
    }

    private _select(provider: string) {
        this.emit('provider-select', { provider });
    }

    private _status(row: AIProviderNetwork) {
        if (row.active === 'blocked') return this.t('provider_network.blocked');
        if (row.provider.startsWith('custom:')) return this.t('settings_page.ai_providers.own_server');
        return this.t(this.connectedProviders.has(row.provider)
            ? 'settings_page.ai_providers.key_saved' : 'settings_page.ai_providers.platform_access');
    }

    private _systemRule(row: AIProviderNetwork) {
        return this.network?.system && !row.provider.startsWith('custom:');
    }

    private async _choose(row: AIProviderNetwork, mode: ProviderEgress | null) {
        if (this.feedback?.phase === 'saving' || mode === row.override) return;
        if (mode === 'blocked') {
            const prompt = this._systemRule(row) ? this.t('provider_network.confirm_system', { provider: name(row) })
                : this.t('provider_network.confirm', { provider: name(row) });
            if (!await platformConfirm(prompt, {
                variant: 'danger', confirmVariant: 'danger', title: this.t('provider_network.block'),
                confirmText: this.t('provider_network.block'), cancelText: this.t('api_key_modal.cancel'),
            })) return;
        }
        if (this._current === row && this.isConnected) this.emit('network-change', { row, mode } satisfies NetworkEdit);
    }

    private _browse(event: KeyboardEvent) {
        if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
        event.preventDefault();
        const items = Array.from(this.renderRoot.querySelectorAll<HTMLButtonElement>('.entry'));
        const index = items.findIndex(item => item.matches(':focus'));
        const next = index + (event.key === 'ArrowDown' ? 1 : -1);
        items[Math.max(0, Math.min(next, items.length - 1))]?.focus();
    }

    private _picker(rows: AIProviderNetwork[], row: AIProviderNetwork) {
        const query = this._query?.trim().toLowerCase();
        const visible = query ? rows.filter(item => (item.label + ' ' + item.provider).toLowerCase().includes(query)) : rows;
        const tabStop = visible.includes(row) ? row : visible[0];
        return html`
            <aside class="directory" aria-label=${this.t('provider_network.provider')} @keydown=${this._browse}>
                <platform-field type="string" mode="edit" input-type="search"
                    .placeholder=${this.t('provider_network.search')} .value=${this._query ?? ''}
                    @change=${(event: CustomEvent<{ value: string }>) => { this._query = event.detail.value; }}
                    @keydown=${(event: KeyboardEvent) => {
                        if (event.key === 'Enter' && visible.length === 1 && visible[0]) this._select(visible[0].provider);
                    }}>
                </platform-field>
                <div class="results">
                    ${visible.map(item => html`
                        <button class="btn btn-ghost entry" type="button" aria-current=${String(item === row)}
                            data-provider=${item.provider} tabindex=${item === tabStop ? 0 : -1} @click=${() => { this._select(item.provider); }}>
                            <span class="identity" aria-hidden="true">${item.label.slice(0, 2).toUpperCase()}</span>
                            <span>${item.label}<small ?data-connected=${this.connectedProviders.has(item.provider) && item.active !== 'blocked'}>${this._status(item)}</small></span>
                            ${item.active === 'blocked' ? html`<platform-icon name="lock" size="15"></platform-icon>`
                                : item === row ? html`<platform-icon name="arrow-right" size="16"></platform-icon>` : nothing}
                        </button>`)}
                    ${!visible.length ? html`<div class="empty" role="status">
                        <p>${this.t('provider_network.empty')}</p>
                        <button type="button" class="btn btn-ghost" @click=${() => { this._query = ''; }}>
                            ${this.t('router_console.clear_search')}
                        </button></div>` : nothing}
                </div>
            </aside>`;
    }

    private _option(row: AIProviderNetwork, mode: typeof routes[number]) {
        const locked = !row.choices.includes(mode);
        const selected = row.active === mode;
        const saving = this.feedback?.phase === 'saving';
        const pending = saving && this.feedback?.row === row && this.feedback.mode === mode;
        return html`<button class="btn btn-ghost route" type="button" data-mode=${mode}
            aria-pressed=${String(selected)} ?disabled=${locked} aria-disabled=${String(locked || saving)}
            ?data-pending=${pending} @click=${() => this._choose(row, mode)}>
            <span class="path" aria-hidden="true">
                <span class="icons">${paths[mode].map((icon, index) => html`
                    ${index ? html`<platform-icon name="arrow-right" size="14"></platform-icon>` : nothing}
                    <platform-icon name=${icon} size="18"></platform-icon>`)}</span>
                ${locked ? html`<platform-icon name="lock" size="15"></platform-icon>`
                    : pending ? html`<platform-icon name="clock" size="16"></platform-icon>`
                    : html`<span class="mark">${selected ? html`<platform-icon name="check" size="13"></platform-icon>` : nothing}</span>`}
            </span>
            <span>${this.t('provider_network.' + mode)}</span>
            <span class="helper">${this.t('provider_network.' + mode + '_help')}</span>
        </button>`;
    }

    override render() {
        const row = this._current;
        if (!row || !this.network) return nothing;
        const system = this._systemRule(row);
        const restricted = routes.some(route => !row.choices.includes(route));
        const blocked = row.active === 'blocked';
        const busy = this.feedback?.phase === 'saving';
        const feedback = this.feedback?.row === row ? this.feedback.phase : null;
        return html`
            ${this.provider ? nothing : html`<header>
                <h3>${this.t('settings_page.ai_providers.connections')}</h3>
                <slot name="actions"></slot>
            </header>`}
            <div class=${this.provider ? 'workspace' : 'workspace with-list'}>
                ${this.provider ? nothing : this._picker(this.network.providers, row)}
                <section class="editor">
                    <div class="intro">
                        ${this.provider ? nothing : html`
                            <platform-field class="compact" type="enum" mode="edit" .label=${this.t('provider_network.provider')}
                                .value=${row.provider} .config=${{ allowBlank: false, values: this.network.providers.map(item => ({
                                    value: item.provider, label: name(item) + ' · ' + this._status(item),
                                })) }}
                                @change=${(event: CustomEvent<{ value: string }>) => {
                                    this._select(event.detail.value);
                                    this._query = '';
                                }}>
                            </platform-field>`}
                        ${row.provider.startsWith('custom:') ? nothing : html`<h4>${row.label}</h4>`}
                    </div>
                    <slot></slot>
                    ${keyed(row.provider, html`<details>
                    <summary>
                        <platform-icon name="globe" size="16"></platform-icon>
                        ${this.t('provider_network.title')}
                        <span class=${blocked ? 'mode blocked' : 'mode'}>${this.t('provider_network.' + row.active)}</span>
                    </summary>
                    <div class="options">
                        <span class="scope"><platform-icon name=${system ? 'shield' : 'users'} size="15"></platform-icon>
                            ${system ? this.t('provider_network.system') : this.t('provider_network.company')}</span>
                        <p>${system ? this.t('provider_network.system_help') : this.t('provider_network.company_help')}</p>
                    <div class="grid" role="group" aria-label=${this.t('provider_network.title')} aria-busy=${String(busy)}>
                        ${routes.map(mode => this._option(row, mode))}
                    </div>
                    ${restricted ? html`<p class="notice"><platform-icon name="lock" size="15"></platform-icon>
                        ${row.inherited === 'blocked' ? this.t(this.network.system ? 'provider_network.disabled_system' : 'provider_network.disabled') :
                            blocked && row.override !== 'blocked' ? this.t('provider_network.conflict') :
                                this.t('provider_network.restricted')}</p>` : nothing}
                    ${!this.network.proxyConfigured && !blocked && row.active !== 'direct' ? html`
                        <p class="notice" role="alert">${row.active === 'direct_then_proxy' ? this.t('provider_network.no_backup')
                            : this.t('provider_network.no_proxy')}</p>` : nothing}
                    <div class="toolbar">
                        <div class="status" role="status">
                            ${busy && this.feedback ? this.t('provider_network.saving', { provider: name(this.feedback.row),
                                route: this.t('provider_network.' + (this.feedback.mode ?? this.feedback.row.inherited)) })
                                : html`
                                ${blocked ? html`<platform-icon name="lock" size="16"></platform-icon>` : nothing}
                                ${blocked ? html`<strong>${this.t('provider_network.blocked')}</strong>` : html`
                                    <strong>${row.override === null ? this.t('provider_network.inherited') : this.t('provider_network.pinned')}</strong>`}
                                ${feedback === 'saved' ? html`<span class="success">${this.t('provider_network.saved')}</span>` : nothing}`}
                        </div>
                        <div class="actions">
                            ${row.override !== null ? html`<button type="button" class="btn btn-ghost" data-action="reset"
                                ?disabled=${busy} @click=${() => this._choose(row, null)}>
                                <platform-icon name="undo" size="15"></platform-icon>
                                ${this.t('provider_network.reset', { route: this.t('provider_network.' + row.inherited) })}
                            </button>` : nothing}
                            ${!blocked ? html`<button type="button" class="btn btn-ghost" data-action="block"
                                ?disabled=${busy} @click=${() => this._choose(row, 'blocked')}>${this.t('provider_network.block')}</button>` : nothing}
                        </div>
                    </div>
                    ${this.feedback?.phase === 'error' ? html`<div role="alert">
                        <span>${this.t('provider_network.error', { provider: name(this.feedback.row) })}</span>
                        <button type="button" class="btn btn-ghost" @click=${() => this.emit('network-reload')}>
                            ${this.t('router_limits.refresh')}
                        </button></div>` : nothing}
                    </div></details>`)}
                </section>
            </div>`;
    }
}

customElements.define('provider-network', ProviderNetwork);
