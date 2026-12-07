/**
 * flows-agent-memory-resource-editor — явное имя NetWorkle namespace памяти.
 */

import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { OpController, ResourceController } from '@platform/lib/base/use-resource.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-icon.js';
import { LAST_NAMESPACE_STORAGE_KEY } from '@platform/lib/utils/platform-namespace.js';
import { storageGetJson, storageSetJson } from '@platform/lib/utils/platform-storage.js';
import './flows-base-resource-editor.js';

export class FlowsAgentMemoryResourceEditor extends PlatformElement {
    static i18nNamespace = 'flows';
    static override properties: PropertyDeclarations = {
        resourceId: { type: String },
        resource: { type: Object },
        compactHeader: { type: Boolean, reflect: true, attribute: 'compact-header' },
        _probeQuery: { type: String, state: true },
        _probeResult: { type: Object, state: true },
        _probeError: { type: Boolean, state: true },
    };
    declare resourceId: string;
    declare resource: Record<string, unknown> | null;
    declare compactHeader: boolean;

    static override styles: CSSResultGroup = [PlatformElement.styles, css`
        :host{display:block}
        .open-memory {
            display: inline-flex; align-items: center; gap: var(--space-1);
            margin-top: var(--space-2);
            font-size: var(--text-sm); color: var(--accent);
            text-decoration: none; cursor: pointer;
        }
        .open-memory:hover { text-decoration: underline; }
        .probe { margin-top: var(--space-3); border-top: 1px solid var(--border); padding-top: var(--space-2); }
        .probe-title { font-size: var(--text-sm); font-weight: 600; color: var(--text-primary); margin-bottom: var(--space-2); }
        .probe-row { display: flex; gap: var(--space-2); }
        .probe-input {
            flex: 1; min-width: 0; padding: var(--space-2) var(--space-3);
            border: 1px solid var(--border); border-radius: var(--radius-md);
            font-size: var(--text-sm); background: var(--bg-primary); color: var(--text-primary);
        }
        .probe-button {
            padding: var(--space-2) var(--space-3); border: none; border-radius: var(--radius-md);
            background: var(--accent); color: var(--text-on-accent, #fff);
            font-size: var(--text-sm); cursor: pointer; white-space: nowrap;
        }
        .probe-button:disabled { opacity: 0.5; cursor: default; }
        .probe-mission { font-size: var(--text-xs); color: var(--text-secondary); font-style: italic; margin: var(--space-2) 0; }
        .probe-empty { font-size: var(--text-sm); color: var(--text-secondary); margin-top: var(--space-2); }
        .probe-item { margin-top: var(--space-2); padding: var(--space-2); border: 1px solid var(--border); border-radius: var(--radius-md); }
        .probe-item-head { display: flex; gap: var(--space-2); align-items: baseline; }
        .probe-item-type { font-size: var(--text-xs); color: var(--accent); font-weight: 600; }
        .probe-item-name { font-size: var(--text-sm); font-weight: 600; flex: 1; min-width: 0; }
        .probe-item-score { font-size: var(--text-xs); color: var(--text-secondary); }
        .probe-item-content { font-size: var(--text-sm); color: var(--text-primary); margin-top: var(--space-1); white-space: pre-wrap; }
        .probe-item-channels { display: flex; gap: var(--space-1); margin-top: var(--space-1); flex-wrap: wrap; }
        .probe-channel {
            font-size: var(--text-xs); padding: 1px var(--space-2); border-radius: var(--radius-full, 999px);
            background: var(--accent-soft, rgba(99,102,241,0.12)); color: var(--accent);
        }
    `];

    private _companyId: SelectController<string | null>;
    private _namespaceEnsure: OpController;
    private _recallOp: OpController;
    private _namespaces: ResourceController;
    private _namespacesLoaded: boolean;
    private declare _probeQuery: string;
    private declare _probeResult: Record<string, unknown> | null;
    private declare _probeError: boolean;

    constructor() {
        super();
        this.resourceId = '';
        this.resource = null;
        this.compactHeader = false;
        this._companyId = this.select((state) => state.auth.activeCompanyId);
        this._namespaceEnsure = this.useOp('crm/namespace_ensure');
        this._recallOp = this.useOp('crm/recall_memory');
        this._probeQuery = '';
        this._probeResult = null;
        this._probeError = false;
        this._namespaces = this.useResource('crm/namespaces');
        this._namespacesLoaded = false;
    }

    override connectedCallback(): void {
        super.connectedCallback();
        if (!this._namespacesLoaded) {
            this._namespacesLoaded = true;
            this._namespaces.load({});
        }
    }

    /** Имена существующих банков памяти компании — подсказки в поле имени:
     *  пользователь выбирает готовый банк из списка или вписывает имя нового. */
    private _memoryBankSuggestions(): string[] {
        const items = this._namespaces.items;
        if (!Array.isArray(items)) {
            return [];
        }
        const names: string[] = [];
        for (const item of items) {
            if (item === null || typeof item !== 'object') {
                continue;
            }
            const record = item as Record<string, unknown>;
            const settings = record.crm_settings;
            const isBank =
                settings !== null &&
                typeof settings === 'object' &&
                (settings as Record<string, unknown>).agent_memory_bank === true;
            const name = typeof record.name === 'string' ? record.name : '';
            if (isBank && name.length > 0 && !names.includes(name)) {
                names.push(name);
            }
        }
        return names;
    }

    /** Активирует пространство памяти в NetWorkle до перехода по href — выбор читается при старте CRM.
     *  Банк создаётся из шаблона agent_memory при первом переходе: пользователь не обязан
     *  знать, что пространство надо заводить руками, — клик по ссылке и есть настройка. */
    private _onOpenMemory(namespace: string): void {
        void this._namespaceEnsure.run({
            name: namespace,
            template_id: 'agent_memory',
            description: null,
        });
        const companyId = this._companyId.value;
        if (typeof companyId !== 'string' || companyId.trim().length === 0) {
            return;
        }
        const existing = storageGetJson(LAST_NAMESPACE_STORAGE_KEY);
        const map =
            existing && typeof existing === 'object' && !Array.isArray(existing)
                ? { ...(existing as Record<string, string>) }
                : {};
        map[companyId.trim()] = namespace;
        storageSetJson(LAST_NAMESPACE_STORAGE_KEY, map);
    }


    /** Recall-отладчик: тот же op crm/recall_memory с конфигом ноды — разработчик
     *  видит ровно то, что агент вспомнит, ДО запуска. Ни у кого из memory-решений
     *  такого нет: проверка памяти — часть редактора агента, а не отдельная система. */
    private async _runProbe(config: Record<string, unknown>): Promise<void> {
        console.log('PROBE-COMP entered, q=' + this._probeQuery);
        const namespace = typeof config.namespace === 'string' ? config.namespace.trim() : '';
        const query = this._probeQuery.trim();
        if (namespace.length === 0 || query.length === 0) {
            console.log('PROBE-COMP early-return ns=' + namespace + ' q=' + query);
            return;
        }
        const request: Record<string, unknown> = {
            namespace,
            query,
            budget: typeof config.recall_budget === 'string' ? config.recall_budget : 'standard',
            max_tokens: typeof config.max_tokens === 'number' ? config.max_tokens : 2048,
            include_source: config.include_sources !== false,
        };
        if (typeof config.freshness_days === 'number' && config.freshness_days >= 1) {
            const now = new Date();
            const start = new Date(now.getTime() - config.freshness_days * 86400000);
            request.occurred_start = start.toISOString();
            request.occurred_end = now.toISOString();
        }
        this._probeError = false;
        this._probeResult = null;
        try {
            console.log('PROBE-COMP calling run');
            const response = await this._recallOp.run(request);
            console.log('PROBE-COMP run resolved ' + JSON.stringify(response).slice(0, 80));
            this._probeResult = response && typeof response === 'object'
                ? response as Record<string, unknown>
                : { items: [] };
        } catch (err) {
            console.log('PROBE-COMP run error: ' + String(err));
            this._probeError = true;
            this._probeResult = null;
        }
    }

    private _matchTypeLabel(raw: unknown): string {
        const key = typeof raw === 'string' ? raw : '';
        const map: Record<string, string> = {
            text: this.t('agent_memory_resource_editor.channel_text'),
            semantic: this.t('agent_memory_resource_editor.channel_semantic'),
            graph: this.t('agent_memory_resource_editor.channel_graph'),
            time: this.t('agent_memory_resource_editor.channel_time'),
        };
        const label = key in map ? map[key] : undefined;
        return typeof label === 'string' ? label : key;
    }

    private _renderProbeSection(config: Record<string, unknown>, namespace: string): TemplateResult | string {
        console.log('PROBE-RENDER section, ns=' + namespace);
        if (namespace.length === 0) {
            return '';
        }
        const items = this._probeResult !== null && Array.isArray(this._probeResult.items)
            ? this._probeResult.items as Array<Record<string, unknown>>
            : [];
        const mission = this._probeResult !== null && typeof this._probeResult.recall_mission === 'string'
            ? this._probeResult.recall_mission
            : '';
        let busyRaw: unknown = 'thrown';
        try { busyRaw = this._recallOp.busy; } catch (e) { console.log('PROBE-BUSY throws: ' + String(e)); }
        const running = busyRaw === true;
        return html`
            <div slot="settings" class="probe">
                <div class="probe-title">${this.t('agent_memory_resource_editor.probe_title')}</div>
                <div class="probe-row">
                    <input
                        class="probe-input"
                        type="text"
                        .placeholder=${this.t('agent_memory_resource_editor.probe_placeholder')}
                        .value=${this._probeQuery}
                        @input=${(e: InputEvent) => {
                            this._probeQuery = (e.target as HTMLInputElement).value;
                        }}
                        @keydown=${(e: KeyboardEvent) => {
                            if (e.key === 'Enter') {
                                void this._runProbe(config);
                            }
                        }}
                    />
                    <button
                        class="probe-button"
                        ?disabled=${running || this._probeQuery.trim().length === 0}
                        @click=${() => { console.log('PROBE-CLICK fired'); void this._runProbe(config); }}
                    >${this.t('agent_memory_resource_editor.probe_run')}</button>
                </div>
                ${this._probeError
                    ? html`<div class="probe-empty">${this.t('agent_memory_resource_editor.probe_error')}</div>`
                    : ''}
                ${this._probeResult !== null
                    ? html`
                        ${mission.length > 0
                            ? html`<div class="probe-mission">${mission}</div>`
                            : ''}
                        ${items.length === 0
                            ? html`<div class="probe-empty">${this.t('agent_memory_resource_editor.probe_empty')}</div>`
                            : items.map((item) => html`
                                <div class="probe-item">
                                    <div class="probe-item-head">
                                        <span class="probe-item-type">${String(item.entity_type ?? '')}</span>
                                        <span class="probe-item-name">${String(item.name ?? '')}</span>
                                        <span class="probe-item-score">${typeof item.score === 'number' ? item.score.toFixed(2) : ''}</span>
                                    </div>
                                    <div class="probe-item-content">${String(item.content ?? '')}</div>
                                    <div class="probe-item-channels">
                                        ${Array.isArray(item.match_types)
                                            ? item.match_types.map((mt) => html`<span class="probe-channel">${this._matchTypeLabel(mt)}</span>`)
                                            : ''}
                                    </div>
                                </div>
                            `)}
                    `
                    : ''}
            </div>
        `;
    }

    override render(): TemplateResult {
        console.log('PROBE-RENDER main');
        const config = this.resource && typeof this.resource.config === 'object' && this.resource.config !== null
            ? this.resource.config as Record<string, unknown>
            : {};
        const namespace = typeof config.namespace === 'string' ? config.namespace : '';
        return html`
            <flows-base-resource-editor
                .resourceId=${this.resourceId}
                .resource=${this.resource}
                resourceType="agent_memory"
                .compactHeader=${this.compactHeader}
                @change=${(e: CustomEvent) => this.emit('change', e.detail)}
            >
                <platform-field
                    slot="settings"
                    type="string"
                    mode="edit"
                    .label=${this.t('agent_memory_resource_editor.field_namespace')}
                    .hint=${this.t('agent_memory_resource_editor.hint_namespace')}
                    .suggestions=${this._memoryBankSuggestions()}
                    .value=${namespace}
                    @change=${(e: CustomEvent) => {
                        const value = typeof e.detail?.value === 'string' ? e.detail.value : '';
                        this.emit('change', {
                            resourceId: this.resourceId,
                            patch: { config: { ...config, namespace: value.trim() } },
                        });
                    }}
                ></platform-field>
                <platform-field
                    slot="settings"
                    type="enum"
                    mode="edit"
                    .label=${this.t('agent_memory_resource_editor.field_recall_budget')}
                    .hint=${this.t('agent_memory_resource_editor.hint_recall_budget')}
                    .config=${{
                        values: [
                            { value: 'narrow', label: this.t('agent_memory_resource_editor.budget_narrow') },
                            { value: 'standard', label: this.t('agent_memory_resource_editor.budget_standard') },
                            { value: 'wide', label: this.t('agent_memory_resource_editor.budget_wide') },
                        ],
                    }}
                    .value=${typeof config.recall_budget === 'string' ? config.recall_budget : 'standard'}
                    @change=${(e: CustomEvent) => {
                        const value = typeof e.detail?.value === 'string' ? e.detail.value : 'standard';
                        this.emit('change', {
                            resourceId: this.resourceId,
                            patch: { config: { ...config, recall_budget: value } },
                        });
                    }}
                ></platform-field>
                <platform-field
                    slot="settings"
                    type="number"
                    mode="edit"
                    .label=${this.t('agent_memory_resource_editor.field_max_tokens')}
                    .hint=${this.t('agent_memory_resource_editor.hint_max_tokens')}
                    .value=${typeof config.max_tokens === 'number' ? config.max_tokens : 2048}
                    @change=${(e: CustomEvent) => {
                        const num = Number(e.detail?.value);
                        if (!Number.isFinite(num)) {
                            return;
                        }
                        this.emit('change', {
                            resourceId: this.resourceId,
                            patch: { config: { ...config, max_tokens: Math.max(128, Math.min(16384, Math.round(num))) } },
                        });
                    }}
                ></platform-field>
                <platform-field
                    slot="settings"
                    type="number"
                    mode="edit"
                    .label=${this.t('agent_memory_resource_editor.field_freshness_days')}
                    .hint=${this.t('agent_memory_resource_editor.hint_freshness_days')}
                    .value=${typeof config.freshness_days === 'number' ? config.freshness_days : ''}
                    @change=${(e: CustomEvent) => {
                        const raw = e.detail?.value;
                        const num = Number(raw);
                        const days = raw === '' || raw === null || !Number.isFinite(num) || num < 1
                            ? null
                            : Math.round(num);
                        this.emit('change', {
                            resourceId: this.resourceId,
                            patch: { config: { ...config, freshness_days: days } },
                        });
                    }}
                ></platform-field>
                <platform-field
                    slot="settings"
                    type="boolean"
                    mode="edit"
                    .label=${this.t('agent_memory_resource_editor.field_capture_enabled')}
                    .hint=${this.t('agent_memory_resource_editor.hint_capture_enabled')}
                    .value=${config.capture_enabled !== false}
                    @change=${(e: CustomEvent) => {
                        this.emit('change', {
                            resourceId: this.resourceId,
                            patch: { config: { ...config, capture_enabled: e.detail?.value === true } },
                        });
                    }}
                ></platform-field>
                <platform-field
                    slot="settings"
                    type="boolean"
                    mode="edit"
                    .label=${this.t('agent_memory_resource_editor.field_include_sources')}
                    .hint=${this.t('agent_memory_resource_editor.hint_include_sources')}
                    .value=${config.include_sources !== false}
                    @change=${(e: CustomEvent) => {
                        this.emit('change', {
                            resourceId: this.resourceId,
                            patch: { config: { ...config, include_sources: e.detail?.value === true } },
                        });
                    }}
                ></platform-field>
                ${this._renderProbeSection(config, namespace)}
                ${namespace.length > 0
                    ? html`
                        <a
                            slot="settings"
                            class="open-memory"
                            href="/crm/notes"
                            @click=${() => this._onOpenMemory(namespace)}
                        >
                            <platform-icon name="ai" size="14"></platform-icon>
                            ${this.t('agent_memory_resource_editor.open_memory')}
                        </a>
                    `
                    : ''}
            </flows-base-resource-editor>
        `;
    }
}

customElements.define('flows-agent-memory-resource-editor', FlowsAgentMemoryResourceEditor);
