/**
 * flows-agent-memory-resource-editor — явное имя NetWorkle namespace памяти.
 */

import { memoryReadScope } from '../../../../networkle/ui/_helpers/memory-query.js';
import { memoryTypeLabel } from '../../../../networkle/ui/components/networkle-memory-probe.js';
import { formatPlatformDate } from '@platform/lib/utils/format-platform-date.js';
import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { EntitySearchQueryRequest } from '@platform/lib/events/wire/networkle.gen.js';
import { memoryCounts, memoryAddress } from '../../_helpers/flows-memory-attach.js';
import type { MemoryPulse } from './flows-memory-status.js';
import './flows-memory-status.js';
import type { ControllerFor, OpController, ResourceController } from '@platform/lib/base/use-resource.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import { setPlatformNamespaceSelection } from '@platform/lib/utils/platform-namespace.js';
import './flows-base-resource-editor.js';
import { NetworkleMiniGraph } from '../../../../networkle/ui/components/networkle-mini-graph.js';
import { asObject, isPlainObject } from '../../_helpers/flows-resolvers.js';

export class FlowsAgentMemoryResourceEditor extends PlatformElement {
    static i18nNamespace = 'flows';
    static override properties: PropertyDeclarations = {
        resourceId: { type: String },
        resource: { type: Object },
        bankLocked: { type: Boolean },
        inheritedCapture: { type: Boolean },
        compactHeader: { type: Boolean, reflect: true, attribute: 'compact-header' },
        _pulse: { type: Object, state: true },
        _mutating: { state: true },
        _feedItems: { type: Array, state: true },
        _editingId: { type: String, state: true },
        _confirmDeleteId: { type: String, state: true },
    };
    declare resourceId: string;
    declare resource: Record<string, unknown> | null;
    declare bankLocked: boolean;
    declare inheritedCapture: boolean;
    declare compactHeader: boolean;
    private declare _mutating: boolean;

    static override styles: CSSResultGroup = [PlatformElement.styles, css`
        :host{display:block}
        .open-memory {
            display: inline-flex; align-items: center; gap: var(--space-1);
            margin-top: var(--space-2);
            font-size: var(--text-sm); color: var(--accent);
            text-decoration: none; cursor: pointer;
        }
        .open-memory:hover { text-decoration: underline; }
        .probe-mission { font-size: var(--text-xs); color: var(--text-secondary); font-style: italic; margin: var(--space-2) 0; }
        .memory-pulse { margin-top: var(--space-3); border-top: 1px solid var(--border-default); padding-top: var(--space-2); }
        .memory-pulse-title { font-size: var(--text-sm); font-weight: 600; color: var(--text-primary); margin-bottom: var(--space-1); }
        .memory-item { margin-top: var(--space-2); padding: var(--space-2); border: 1px solid var(--border-default); border-radius: var(--radius-md); }
        .memory-item-head { display: flex; gap: var(--space-2); align-items: baseline; }
        .memory-item-head[role="button"] { cursor: pointer; }
        .memory-item-head:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
        .memory-item-head[role="button"]:is(:hover, :focus-visible) .memory-item-name { color: var(--accent); }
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
        .memory-graph { margin-top: var(--space-3); border-top: 1px solid var(--border-default); padding-top: var(--space-2); }
        .memory-graph-title { font-size: var(--text-sm); font-weight: 600; color: var(--text-primary); margin-bottom: var(--space-1); }
        .memory-graph-empty { font-size: var(--text-sm); color: var(--text-secondary); }
        .memory-graph-canvas { height: 220px; border: 1px solid var(--border-default); border-radius: var(--radius-md); overflow: hidden; }
    `];

    private _companyId: SelectController<string | null>;
    private _namespaceEnsure: OpController;
    private _namespaces: ResourceController;
    private _namespacesLoaded: boolean;
    private declare _pulse: MemoryPulse;
    private declare _feedItems: Array<Record<string, unknown>>;
    private declare _editingId: string | null;
    private declare _confirmDeleteId: string | null;
    private _aggregateOp: ControllerFor<'networkle/entity_aggregate'>;
    private _searchOp: ControllerFor<'networkle/entity_search'>;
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
        this._namespaceEnsure = this.useOp('networkle/namespace_ensure');
        this._namespaces = this.useResource('networkle/namespaces');
        this._namespacesLoaded = false;
        this._mutating = false;
        this._aggregateOp = this.useOp('networkle/entity_aggregate');
        this._searchOp = this.useOp('networkle/entity_search');
        this._updateOp = this.useOp('networkle/entity_update');
        this._entitiesRemove = this.useResource('networkle/entities');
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
            if (!isPlainObject(item)) continue;
            const settings = item.networkle_settings;
            const isBank = isPlainObject(settings) && settings.agent_memory_bank === true;
            const name = typeof item.name === 'string' ? item.name : '';
            if (isBank && name.length > 0 && !names.includes(name)) {
                names.push(name);
            }
        }
        return names;
    }

    /** Активирует пространство памяти в NetWorkle до перехода по href — выбор читается при старте NETWORKLE.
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
        setPlatformNamespaceSelection(companyId, namespace);
    }

    /** Пульс и лента памяти — обычные сущности NetWorkle через обычные ops:
     *  никакого memory-only backend, банк читается тем же контрактом, что лента NETWORKLE. */
    private async _loadMemoryState(namespace: string): Promise<void> {
        if (namespace.length === 0) {
            return;
        }
        if (this._pulse === 'failed') this._pulse = null;
        const memoryTypesFilter: EntitySearchQueryRequest['filters'] = {
            $or: [
                { field: 'entity_type', op: '$eq', value: 'fact' },
                { field: 'entity_type', op: '$eq', value: 'observation' },
                { field: 'entity_type', op: '$eq', value: 'mental_model' },
            ],
        };
        const [aggregate, page] = await Promise.all([
            this._aggregateOp.run({ namespace }),
            this._searchOp.run({ namespace, limit: 30, filters: memoryTypesFilter }),
        ]);
        if (!this.isConnected || this._loadedFor !== namespace) return;
        const counts = memoryCounts(aggregate);
        if (counts === null || page === null) {
            this._pulse = 'failed';
            this._feedItems = [];
            return;
        }
        this._pulse = counts;
        this._feedItems = page.items.slice(0, 8);
        this.emit('memory-counts', { namespace, counts });
    }

    override willUpdate(changed: Map<string, unknown>): void {
        super.willUpdate(changed);
        const config = asObject(this.resource?.config);
        const namespace = memoryAddress({ config }).trim();
        if (namespace !== this._loadedFor) {
            this._loadedFor = namespace;
            this._editingId = null;
            this._confirmDeleteId = null;
            this._pulse = null;
            this._feedItems = [];
            if (typeof config.publication_id !== 'string') {
                void this._loadMemoryState(namespace);
            }
        }
    }

    private _formatStamp(raw: unknown): string {
        if (typeof raw !== 'string' || raw.length === 0) return '';
        return formatPlatformDate(raw, this.platformLocale, {
            day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit',
        });
    }

    private _startEdit(item: Record<string, unknown>): void {
        this._editingId = typeof item.entity_id === 'string' ? item.entity_id : null;
        this._editName = typeof item.name === 'string' ? item.name : '';
        this._editDescription = typeof item.description === 'string' ? item.description : '';
        this._confirmDeleteId = null;
    }

    /** Сохранение правки — обычный entity update NETWORKLE, тот же что в ленте NetWorkle. */
    private async _saveEdit(): Promise<void> {
        const entityId = this._editingId;
        if (entityId === null || this.bankLocked || this._mutating) return;
        this._mutating = true;
        try {
            const updated = await this._updateOp.run({
                entity_id: entityId,
                name: this._editName.trim(),
                description: this._editDescription.trim(),
            });
            if (updated === null || this._editingId !== entityId || !this.isConnected) return;
            this._editingId = null;
            await this._loadMemoryState(this._loadedFor);
        } finally {
            this._mutating = false;
        }
    }

    private async _deleteItem(entityId: string): Promise<void> {
        if (this.bankLocked || this._confirmDeleteId !== entityId || this._mutating) return;
        this._mutating = true;
        try {
            const removed = await this._entitiesRemove.removeAndWait(entityId);
            if (!removed || this._confirmDeleteId !== entityId || !this.isConnected) return;
            this._confirmDeleteId = null;
            await this._loadMemoryState(this._loadedFor);
        } finally {
            this._mutating = false;
        }
    }

    /** Пульс банка + мини-лента памяти: разработчик видит, ЧТО агент запомнил,
     *  прямо в ноде — и правит обычными операциями NetWorkle, не уходя из редактора. */
    private _renderMemorySection(namespace: string): TemplateResult | string {
        if (namespace.length === 0) {
            return '';
        }
        const items = this._feedItems;
        return html`
            <div class="memory-pulse">
                <div class="memory-pulse-title">${this.t('agent_memory_resource_editor.feed_title')}</div>
                <flows-memory-status .pulse=${this._pulse}
                    @retry=${() => this._loadMemoryState(namespace)}></flows-memory-status>
                ${items.map((item) => {
                    const entityId = typeof item.entity_id === 'string' ? item.entity_id : '';
                    const editing = !this.bankLocked && this._editingId !== null && this._editingId === entityId;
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
                                        <platform-button class="memory-save" .loading=${this._mutating} density="compact" @click=${() => void this._saveEdit()}>${this.t('agent_memory_resource_editor.edit_save')}</platform-button>
                                        <platform-button density="compact" variant="ghost" @click=${() => { this._editingId = null; }}>${this.t('agent_memory_resource_editor.edit_cancel')}</platform-button>
                                    </div>
                                `
                                : html`
                                    <div class="memory-item-head"
                                        role=${this.bankLocked ? nothing : 'button'}
                                        tabindex=${this.bankLocked ? nothing : '0'}
                                        @click=${() => !this.bankLocked && this._startEdit(item)}
                                        @keydown=${(event: KeyboardEvent) => {
                                            if (this.bankLocked || (event.key !== 'Enter' && event.key !== ' ')) return;
                                            event.preventDefault();
                                            event.stopPropagation();
                                            this._startEdit(item);
                                        }}>
                                        <span class="memory-item-type">${memoryTypeLabel(this, item.entity_type)}</span>
                                        <span class="memory-item-name">${typeof item.name === 'string' ? item.name : ''}</span>
                                        <span class="memory-item-time">${this._formatStamp(item.created_at)}</span>
                                    </div>
                                    <div class="memory-item-content">${typeof item.description === 'string' ? item.description : ''}</div>
                                    <div class="memory-item-actions">
                                        ${this.bankLocked ? '' : confirming
                                            ? html`
                                                <platform-button
                                                    class="memory-icon-button memory-delete-confirm" .loading=${this._mutating}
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

    /** Мини-граф памяти — тот самый networkle-mini-graph NetWorkle в режиме объёмных шаров:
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
                <networkle-mini-graph
                    embed-chrome
                    show-view-mode-toggle
                    viewMode="3d"
                    .entityId=${rootId}
                    .namespace=${namespace}
                    height="240px"
                    @view-mode-request=${(e: CustomEvent) => {
                        const mode = e.detail?.viewMode;
                        const graph = e.currentTarget;
                        if (graph instanceof NetworkleMiniGraph && typeof mode === 'string') {
                            graph.viewMode = mode;
                        }
                    }}
                ></networkle-mini-graph>
            </div>
        `;
    }

    override render(): TemplateResult {
        const config = asObject(this.resource?.config);
        const published = typeof config.publication_id === 'string';
        const namespace = typeof config.namespace === 'string' ? config.namespace : '';
        return html`
            <flows-base-resource-editor
                .resourceId=${this.resourceId}
                .resource=${this.resource}
                resourceType="agent_memory"
                .compactHeader=${this.compactHeader}
                @change=${(e: CustomEvent) => this.emit('change', e.detail)}
            >
                ${published ? html`
                    <div slot="settings" class="probe-mission">${config.publication_id} · ${this.t('memory_catalog.locked', {}, 'platform')}</div>
                    <platform-field slot="settings" type="number" mode="edit"
                        .label=${this.t('memory_catalog.revision')} .hint=${this.t('memory_catalog.revision_hint')}
                        .value=${config.revision ?? ''}
                        @change=${(event: CustomEvent) => {
                            const value = Number(event.detail.value);
                            const revision = Number.isSafeInteger(value) && value > 0 ? value : null;
                            this.emit('change', { resourceId: this.resourceId, patch: { config: { ...config, revision } } });
                        }}>
                    </platform-field>
                ` : html`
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
                <platform-field slot="settings" type="enum" mode="edit"
                    .label=${this.t('memory_catalog.scope')}
                    .config=${{ values: ['bank', 'bank_and_personal', 'company'].map(value => ({
                        value, label: this.t(`memory_catalog.scope_${value}`),
                    })) }}
                    .value=${memoryReadScope(config)}
                    @change=${(event: CustomEvent) => this.emit('change', {
                        resourceId: this.resourceId, patch: { config: { ...config, read_scope: event.detail.value } },
                    })}>
                </platform-field>
                `}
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

                ${published ? '' : html`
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

                ${this.bankLocked || this.inheritedCapture
                    ? html`<div slot="settings" class="probe-mission">${this.bankLocked ? this.t('memory_catalog.lock_hint', {}, 'platform') : this.t('memory_catalog.inherited_capture')}</div>`
                    : html`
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
                `}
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
                            href="/networkle/notes"
                            @click=${() => this._onOpenMemory(namespace)}
                        >
                            <platform-icon name="ai" size="14"></platform-icon>
                            ${this.t('agent_memory_resource_editor.open_memory')}
                        </a>
                    `
                    : ''}
                `}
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
            </flows-base-resource-editor>
            ${this._renderMemorySection(namespace)}
            ${this._renderMemoryGraphSection(namespace)}
            ${memoryAddress({ config }).trim()
                ? html`<networkle-memory-probe .config=${config}></networkle-memory-probe>` : ''}
        `;
    }
}

customElements.define('flows-agent-memory-resource-editor', FlowsAgentMemoryResourceEditor);
