/**
 * flows-agent-memory-resource-editor — явное имя NetWorkle namespace памяти.
 */

import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { OpController, ResourceController } from '@platform/lib/base/use-resource.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import { LAST_NAMESPACE_STORAGE_KEY } from '@platform/lib/utils/platform-namespace.js';
import { storageGetJson, storageSetJson } from '@platform/lib/utils/platform-storage.js';
import './flows-base-resource-editor.js';
import '../../../../crm/ui/components/crm-mini-graph.js';

export class FlowsAgentMemoryResourceEditor extends PlatformElement {
    static i18nNamespace = 'flows';
    static override properties: PropertyDeclarations = {
        resourceId: { type: String },
        resource: { type: Object },
        compactHeader: { type: Boolean, reflect: true, attribute: 'compact-header' },
        _probeQuery: { type: String, state: true },
        _probeResult: { type: Object, state: true },
        _probeError: { type: Boolean, state: true },
        _pulse: { type: Object, state: true },
        _feedItems: { type: Array, state: true },
        _editingId: { type: String, state: true },
        _confirmDeleteId: { type: String, state: true },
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
        .probe-field { flex: 1; min-width: 0; }
        .probe-run { flex: 0 0 auto; margin-top: var(--space-1); }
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
            font-size: var(--text-xs); padding: 1px var(--space-2); border-radius: var(--radius-full);
            background: var(--accent-subtle); color: var(--accent);
        }
        .memory-pulse { margin-top: var(--space-3); border-top: 1px solid var(--border); padding-top: var(--space-2); }
        .memory-pulse-title { font-size: var(--text-sm); font-weight: 600; color: var(--text-primary); margin-bottom: var(--space-1); }
        .memory-pulse-line { font-size: var(--text-sm); color: var(--text-secondary); margin-bottom: var(--space-2); }
        .memory-pulse-loading { opacity: 0.6; }
        .memory-item { margin-top: var(--space-2); padding: var(--space-2); border: 1px solid var(--border); border-radius: var(--radius-md); }
        .memory-item-head { display: flex; gap: var(--space-2); align-items: baseline; cursor: pointer; }
        .memory-item-head:hover .memory-item-name { color: var(--accent); }
        .memory-item-type { font-size: var(--text-xs); color: var(--accent); font-weight: 600; white-space: nowrap; }
        .memory-item-name { font-size: var(--text-sm); font-weight: 600; flex: 1; min-width: 0; }
        .memory-item-time { font-size: var(--text-xs); color: var(--text-secondary); white-space: nowrap; }
        .memory-item-content { font-size: var(--text-sm); color: var(--text-primary); margin-top: var(--space-1); white-space: pre-wrap; }
        .memory-item-actions { display: flex; gap: var(--space-2); margin-top: var(--space-1); }
        .memory-icon-button platform-icon { display: inline-flex; }
        .memory-action-label {
            position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
            overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0;
        }
        .memory-edit-fields { display: grid; gap: var(--space-2); margin-top: var(--space-1); }
        .memory-graph { margin-top: var(--space-3); border-top: 1px solid var(--border); padding-top: var(--space-2); }
        .memory-graph-title { font-size: var(--text-sm); font-weight: 600; color: var(--text-primary); margin-bottom: var(--space-1); }
        .memory-graph-empty { font-size: var(--text-sm); color: var(--text-secondary); }
        .memory-graph-canvas { height: 220px; border: 1px solid var(--border); border-radius: var(--radius-md); overflow: hidden; }
    `];

    private _companyId: SelectController<string | null>;
    private _namespaceEnsure: OpController;
    private _recallOp: OpController;
    private _namespaces: ResourceController;
    private _namespacesLoaded: boolean;
    private declare _probeQuery: string;
    private declare _probeResult: Record<string, unknown> | null;
    private declare _probeError: boolean;
    private declare _pulse: Record<string, number> | null;
    private declare _feedItems: Array<Record<string, unknown>>;
    private declare _editingId: string | null;
    private declare _confirmDeleteId: string | null;
    private _aggregateOp: OpController;
    private _searchOp: OpController;
    private _updateOp: OpController;
    private _entitiesRemove: ResourceController;
    private _loadedFor: string;
    private _editName: string;
    private _editDescription: string;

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
        this._aggregateOp = this.useOp('crm/entity_aggregate');
        this._searchOp = this.useOp('crm/entity_search');
        this._updateOp = this.useOp('crm/entity_update');
        this._entitiesRemove = this.useResource('crm/entities');
        this._pulse = null;
        this._feedItems = [];
        this._editingId = null;
        this._confirmDeleteId = null;
        this._loadedFor = '';
        this._editName = '';
        this._editDescription = '';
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
        const namespace = typeof config.namespace === 'string' ? config.namespace.trim() : '';
        const query = this._probeQuery.trim();
        if (namespace.length === 0 || query.length === 0) {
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
            const response = await this._recallOp.run(request);
            this._probeResult = response && typeof response === 'object'
                ? response as Record<string, unknown>
                : { items: [] };
        } catch (err) {
            this._probeError = true;
            this._probeResult = null;
        }
    }

    /** Пульс и лента памяти — обычные сущности NetWorkle через обычные ops:
     *  никакого memory-only backend, банк читается тем же контрактом, что лента CRM. */
    private async _loadMemoryState(namespace: string): Promise<void> {
        if (namespace.length === 0) {
            return;
        }
        const memoryTypesFilter = {
            $or: [
                { field: 'entity_type', op: '$eq', value: 'fact' },
                { field: 'entity_type', op: '$eq', value: 'observation' },
                { field: 'entity_type', op: '$eq', value: 'mental_model' },
            ],
        };
        try {
            const aggregate = await this._aggregateOp.run({ namespace });
            const byType = aggregate !== null && typeof aggregate === 'object' && typeof (aggregate as Record<string, unknown>).by_type === 'object'
                ? (aggregate as Record<string, unknown>).by_type as Record<string, number>
                : {};
            this._pulse = byType;
        } catch (err) {
            this._pulse = {};
        }
        try {
            // Один запрос на ленту и граф: лента показывает первые 8, граф — структуру связей до 30
            const page = await this._searchOp.run({ namespace, limit: 30, filters: memoryTypesFilter });
            const items = page !== null && typeof page === 'object' && Array.isArray((page as Record<string, unknown>).items)
                ? (page as Record<string, unknown>).items as Array<Record<string, unknown>>
                : [];
            this._feedItems = items.slice(0, 8);
        } catch (err) {
            this._feedItems = [];
        }
    }

    override willUpdate(changed: Map<string, unknown>): void {
        super.willUpdate(changed);
        const config = this.resource && typeof this.resource.config === 'object' && this.resource.config !== null
            ? this.resource.config as Record<string, unknown>
            : {};
        const namespace = typeof config.namespace === 'string' ? config.namespace.trim() : '';
        if (namespace.length > 0 && namespace !== this._loadedFor) {
            this._loadedFor = namespace;
            this._pulse = null;
            this._feedItems = [];
            void this._loadMemoryState(namespace);
        }
    }

    /** Русская плюрализация: 1 факт, 3 факта, 5 фактов. */
    private _plural(n: number, one: string, few: string, many: string): string {
        const mod10 = n % 10;
        const mod100 = n % 100;
        if (mod10 === 1 && mod100 !== 11) return one;
        if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return few;
        return many;
    }

    /** Человеческие метки типов памяти — не сырые fact/observation из графа. */
    private _memoryTypeLabel(raw: unknown): string {
        const key = typeof raw === 'string' ? raw : '';
        if (key === 'fact') return this.t('agent_memory_resource_editor.type_fact');
        if (key === 'observation') return this.t('agent_memory_resource_editor.type_observation');
        if (key === 'mental_model') return this.t('agent_memory_resource_editor.type_mental_model');
        return key;
    }

    private _formatStamp(raw: unknown): string {
        if (typeof raw !== 'string' || raw.length === 0) return '';
        const date = new Date(raw);
        if (Number.isNaN(date.getTime())) return '';
        return date.toLocaleString(undefined, {
            day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit',
        });
    }

    private _startEdit(item: Record<string, unknown>): void {
        this._editingId = typeof item.entity_id === 'string' ? item.entity_id : null;
        this._editName = typeof item.name === 'string' ? item.name : '';
        this._editDescription = typeof item.description === 'string' ? item.description : '';
        this._confirmDeleteId = null;
    }

    /** Сохранение правки — обычный entity update CRM, тот же что в ленте NetWorkle. */
    private async _saveEdit(): Promise<void> {
        const entityId = this._editingId;
        if (entityId === null) {
            return;
        }
        try {
            await this._updateOp.run({
                entity_id: entityId,
                name: this._editName.trim(),
                description: this._editDescription.trim(),
            });
        } catch (err) {
            return;
        }
        this._editingId = null;
        await this._loadMemoryState(this._loadedFor);
    }

    /** Удаление — обычный entity remove CRM через resource collection. */
    private async _deleteItem(entityId: string): Promise<void> {
        try {
            await this._entitiesRemove.remove(entityId);
        } catch (err) {
            return;
        }
        this._confirmDeleteId = null;
        if (this._editingId === entityId) {
            this._editingId = null;
        }
        await this._loadMemoryState(this._loadedFor);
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

    /** Пульс банка + мини-лента памяти: разработчик видит, ЧТО агент запомнил,
     *  прямо в ноде — и правит обычными операциями NetWorkle, не уходя из редактора. */
    private _renderMemorySection(namespace: string): TemplateResult | string {
        if (namespace.length === 0) {
            return '';
        }
        const pulse = this._pulse;
        const counts: Array<[string, number]> = [];
        if (pulse !== null) {
            const facts = typeof pulse.fact === 'number' ? pulse.fact : 0;
            const observations = typeof pulse.observation === 'number' ? pulse.observation : 0;
            const models = typeof pulse.mental_model === 'number' ? pulse.mental_model : 0;
            if (facts > 0) {
                counts.push([`${facts} ${this._plural(facts, this.t('agent_memory_resource_editor.plural_fact_one'), this.t('agent_memory_resource_editor.plural_fact_few'), this.t('agent_memory_resource_editor.plural_fact_many'))}`, facts]);
            }
            if (observations > 0) {
                counts.push([`${observations} ${this._plural(observations, this.t('agent_memory_resource_editor.plural_observation_one'), this.t('agent_memory_resource_editor.plural_observation_few'), this.t('agent_memory_resource_editor.plural_observation_many'))}`, observations]);
            }
            if (models > 0) {
                counts.push([`${models} ${this._plural(models, this.t('agent_memory_resource_editor.plural_model_one'), this.t('agent_memory_resource_editor.plural_model_few'), this.t('agent_memory_resource_editor.plural_model_many'))}`, models]);
            }
        }
        const items = this._feedItems;
        return html`
            <div class="memory-pulse">
                <div class="memory-pulse-title">${this.t('agent_memory_resource_editor.feed_title')}</div>
                ${pulse === null
                    ? html`<div class="memory-pulse-line memory-pulse-loading">${this.t('agent_memory_resource_editor.pulse_loading')}</div>`
                    : counts.length === 0
                        ? html`<div class="memory-pulse-line">${this.t('agent_memory_resource_editor.pulse_empty')}</div>`
                        : html`<div class="memory-pulse-line">${counts.map((entry) => entry[0]).join(' · ')}</div>`}
                ${items.map((item) => {
                    const entityId = typeof item.entity_id === 'string' ? item.entity_id : '';
                    const editing = this._editingId !== null && this._editingId === entityId;
                    const confirming = this._confirmDeleteId === entityId;
                    return html`
                        <div class="memory-item" data-entity-id=${entityId}>
                            ${editing
                                ? html`
                                    <div class="memory-edit-fields">
                                        <platform-field
                                            class="memory-edit-name"
                                            type="string"
                                            mode="edit"
                                            .label=${this.t('agent_memory_resource_editor.edit_name')}
                                            .value=${this._editName}
                                            @change=${(e: CustomEvent) => {
                                                this._editName = typeof e.detail?.value === 'string' ? e.detail.value : '';
                                            }}
                                        ></platform-field>
                                        <platform-field
                                            class="memory-edit-description"
                                            type="text"
                                            mode="edit"
                                            .label=${this.t('agent_memory_resource_editor.edit_description')}
                                            .value=${this._editDescription}
                                            @change=${(e: CustomEvent) => {
                                                this._editDescription = typeof e.detail?.value === 'string' ? e.detail.value : '';
                                            }}
                                        ></platform-field>
                                    </div>
                                    <div class="memory-item-actions">
                                        <platform-button class="memory-save" density="compact" @click=${() => void this._saveEdit()}>${this.t('agent_memory_resource_editor.edit_save')}</platform-button>
                                        <platform-button density="compact" variant="ghost" @click=${() => { this._editingId = null; }}>${this.t('agent_memory_resource_editor.edit_cancel')}</platform-button>
                                    </div>
                                `
                                : html`
                                    <div class="memory-item-head" @click=${() => this._startEdit(item)}>
                                        <span class="memory-item-type">${this._memoryTypeLabel(item.entity_type)}</span>
                                        <span class="memory-item-name">${typeof item.name === 'string' ? item.name : ''}</span>
                                        <span class="memory-item-time">${this._formatStamp(item.created_at)}</span>
                                    </div>
                                    <div class="memory-item-content">${typeof item.description === 'string' ? item.description : ''}</div>
                                    <div class="memory-item-actions">
                                        ${confirming
                                            ? html`
                                                <platform-button
                                                    class="memory-icon-button memory-delete-confirm"
                                                    icon-only
                                                    danger
                                                    density="dense"
                                                    aria-label=${this.t('agent_memory_resource_editor.delete_confirm')}
                                                    @click=${() => void this._deleteItem(entityId)}
                                                >
                                                    <platform-icon name="trash" size="14"></platform-icon>
                                                    <span class="memory-action-label">${this.t('agent_memory_resource_editor.delete_confirm')}</span>
                                                </platform-button>
                                                <platform-button
                                                    class="memory-icon-button"
                                                    icon-only
                                                    variant="ghost"
                                                    density="dense"
                                                    aria-label=${this.t('agent_memory_resource_editor.edit_cancel')}
                                                    @click=${() => { this._confirmDeleteId = null; }}
                                                >
                                                    <platform-icon name="close" size="14"></platform-icon>
                                                    <span class="memory-action-label">${this.t('agent_memory_resource_editor.edit_cancel')}</span>
                                                </platform-button>
                                            `
                                            : html`<platform-button
                                                class="memory-icon-button memory-delete"
                                                icon-only
                                                danger
                                                variant="ghost"
                                                density="dense"
                                                aria-label=${this.t('agent_memory_resource_editor.delete')}
                                                @click=${(e: Event) => { e.stopPropagation(); this._confirmDeleteId = entityId; }}
                                            >
                                                <platform-icon name="trash" size="14"></platform-icon>
                                                <span class="memory-action-label">${this.t('agent_memory_resource_editor.delete')}</span>
                                            </platform-button>`}
                                    </div>
                                `}
                        </div>
                    `;
                })}
            </div>
        `;
    }

    /** Мини-граф памяти — тот самый crm-mini-graph NetWorkle в режиме объёмных шаров:
     *  разработчик видит структуру памяти живой, переключает вид и уходит в полный граф. */
    private _renderMemoryGraphSection(namespace: string): TemplateResult | string {
        if (namespace.length === 0 || this._feedItems.length === 0) {
            return '';
        }
        // Корень — новейшая запись памяти: supersedes-цепи растут от новых наблюдений
        // к старым, поэтому свежий корень покрывает максимум структуры банка
        const first = this._feedItems[0];
        const rootId = typeof first?.entity_id === 'string' ? first.entity_id : '';
        if (rootId.length === 0) {
            return '';
        }
        return html`
            <div class="memory-graph">
                <div class="memory-graph-title">${this.t('agent_memory_resource_editor.graph_title')}</div>
                <crm-mini-graph
                    embed-chrome
                    show-view-mode-toggle
                    viewMode="3d"
                    .entityId=${rootId}
                    .namespace=${namespace}
                    height="240px"
                    @view-mode-request=${(e: CustomEvent) => {
                        const mode = e.detail?.viewMode;
                        const graph = e.target as HTMLElement & { viewMode: string };
                        if (typeof mode === 'string') {
                            graph.viewMode = mode;
                        }
                    }}
                ></crm-mini-graph>
            </div>
        `;
    }

    private _renderProbeSection(config: Record<string, unknown>, namespace: string): TemplateResult | string {
        if (namespace.length === 0) {
            return '';
        }
        const items = this._probeResult !== null && Array.isArray(this._probeResult.items)
            ? this._probeResult.items as Array<Record<string, unknown>>
            : [];
        const mission = this._probeResult !== null && typeof this._probeResult.recall_mission === 'string'
            ? this._probeResult.recall_mission
            : '';
        const running = this._recallOp.busy === true;
        return html`
            <div class="probe">
                <div class="probe-title">${this.t('agent_memory_resource_editor.probe_title')}</div>
                <div class="probe-row">
                    <platform-field
                        class="probe-field probe-input"
                        type="string"
                        mode="edit"
                        .label=${this.t('agent_memory_resource_editor.probe_query_label')}
                        .placeholder=${this.t('agent_memory_resource_editor.probe_placeholder')}
                        .value=${this._probeQuery}
                        @change=${(e: CustomEvent) => {
                            this._probeQuery = typeof e.detail?.value === 'string' ? e.detail.value : '';
                        }}
                        @keydown=${(e: KeyboardEvent) => {
                            if (e.key === 'Enter') {
                                void this._runProbe(config);
                            }
                        }}
                    ></platform-field>
                    <platform-button
                        class="probe-run probe-button"
                        density="compact"
                        .disabled=${running || this._probeQuery.trim().length === 0}
                        @click=${() => void this._runProbe(config)}
                    >${this.t('agent_memory_resource_editor.probe_run')}</platform-button>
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
                                        <span class="probe-item-type">${this._memoryTypeLabel(item.entity_type)}</span>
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
                    type="enum"
                    mode="edit"
                    .label=${this.t('agent_memory_resource_editor.field_capture_scope')}
                    .hint=${this.t('agent_memory_resource_editor.hint_capture_scope')}
                    .config=${{
                        values: [
                            { value: 'agent', label: this.t('agent_memory_resource_editor.capture_scope_agent') },
                            { value: 'user', label: this.t('agent_memory_resource_editor.capture_scope_user') },
                            { value: 'session', label: this.t('agent_memory_resource_editor.capture_scope_session') },
                        ],
                    }}
                    .value=${typeof config.capture_scope === 'string' ? config.capture_scope : 'agent'}
                    @change=${(e: CustomEvent) => {
                        const value = typeof e.detail?.value === 'string' ? e.detail.value : 'agent';
                        this.emit('change', {
                            resourceId: this.resourceId,
                            patch: { config: { ...config, capture_scope: value } },
                        });
                    }}
                ></platform-field>
                <platform-field
                    slot="settings"
                    type="boolean"
                    mode="edit"
                    .label=${this.t('agent_memory_resource_editor.field_show_in_chat')}
                    .hint=${this.t('agent_memory_resource_editor.hint_show_in_chat')}
                    .value=${config.show_in_chat !== false}
                    @change=${(e: CustomEvent) => {
                        this.emit('change', {
                            resourceId: this.resourceId,
                            patch: { config: { ...config, show_in_chat: e.detail?.value === true } },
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
            ${this._renderMemorySection(namespace)}
            ${this._renderMemoryGraphSection(namespace)}
            ${this._renderProbeSection(config, namespace)}
        `;
    }
}

customElements.define('flows-agent-memory-resource-editor', FlowsAgentMemoryResourceEditor);
