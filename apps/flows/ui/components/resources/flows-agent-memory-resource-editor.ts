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
    `];

    private _companyId: SelectController<string | null>;
    private _namespaceEnsure: OpController;
    private _namespaces: ResourceController;
    private _namespacesLoaded: boolean;

    constructor() {
        super();
        this.resourceId = '';
        this.resource = null;
        this.compactHeader = false;
        this._companyId = this.select((state) => state.auth.activeCompanyId);
        this._namespaceEnsure = this.useOp('crm/namespace_ensure');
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
                        options: [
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
