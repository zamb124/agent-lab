/**
 * flows-llm-node-editor — редактор llm_node.
 *
 * Секции стеком:
 *   1. Промпт (core `<platform-markdown-editor>` с подсветкой `{var}`, `{?opt}`,
 *      `{var|default}`, `{for ... endfor}`, `@var:`, `@state:`, hover-tooltip
 *      со значением переменной из `flowVariables`, автокомплитом по `{` и
 *      `@var:`, режимами Preview / Split / Fullscreen).
 *   2. LLM (`flows-llm-config-editor`): база — `llm_resource_key` в сайдбаре «Закреплённые ресурсы»;
 *      при заданном ключе форма только для чтения и показывает слитый конфиг ресурса ветки/каталога.
 *   3. Контекст (`cfg.llm_context`, `cfg.llm_context_resource_key`): company/resource/node overlay.
 *   4. Фильтр сообщений (`cfg.messages_filter`: 'all' | 'own' | string[]).
 *   5. Режим вывода — toggle Tools / Structured Output (`cfg.structured_output`).
 *   6a. Tools-режим (`structured_output=false`):
 *       - ReAct loop (`cfg.react`: loop_mode + max_iterations в одной строке;
 *         при explicit — exit_tool как enum (`finish` + tools ноды, имена совпадают
 *         с LLM-calling именем `sanitize(tool_id)` как в backend) + strict; reminder_message);
 *       - Инструменты (`cfg.tools: ToolReference[]`): chips (иконка + имя) + выбор из библиотеки.
 *   6b. Structured-режим (`structured_output=true`):
 *       - Output JSON Schema (`cfg.output_schema`): при первом включении подставляется
 *         учебный strict-шаблон; пустой конфиг показывает тот же шаблон до сохранения.
 *
 * Tools и Structured Output взаимоисключающи: если включён Structured Output,
 * tools и react-секция не отображаются.
 *
 * Все поля — top-level свойства NodeConfig. Никаких parameters_schema.
 */

import { flowCodeLanguageIconName } from '../../_helpers/flows-code-languages.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import { resourcesBundleResource } from '../../events/resources/resources-bundle.resource.js';
import type { OpController, ResourceController, ControllerFor } from '@platform/lib/base/use-resource.js';
import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/fields/platform-field.js';
import './flows-base-node-editor.js';
import '@platform/lib/components/platform-markdown-editor.js';
import '../editors/flows-llm-config-editor.js';
import '@platform/lib/components/schema/platform-schema-editor.js';
import '@platform/lib/components/llm/llm-context-editor.js';
import '@platform/lib/components/platform-segmented-control.js';
import '@platform/lib/components/platform-button.js';
import { modelChoice } from '@platform/lib/components/llm/model-choice.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-help-hint.js';
import '@platform/lib/components/platform-switch.js';
import { asObject, isPlainObject } from '../../_helpers/flows-resolvers.js';
import { resolveResourceForPanel } from '../../_helpers/flows-branch-resource.js';
import {
    attachMemoryToNode,
    detachMemoryFromNode,
    flowMemoryEntries,
    memoryNamespaceOf,
    memoryCounts,
    freeResourceKey,
    memoryAddress,
} from '../../_helpers/flows-memory-attach.js';
import '../resources/flows-agent-memory-resource-editor.js';
import '../resources/flows-memory-catalog.js';
import type { MemoryCatalog, MemoryPublication, MemoryBankPolicy } from '@platform/lib/events/wire/crm.gen.js';
import { AGENT_SKILL_ICON, replaceAttachedAgentSkillId } from '../../_helpers/agent-skill-map.js';
import { getNodeTypeMeta } from '../../_helpers/node-icons.js';
import {
    getToolRefVisualMeta,
    getToolLabel,
    toolRefLanguage,
    isLocalToolRef,
    normalizeToolRef as normalizeVisualToolRef,
} from '../../_helpers/flows-tool-visual.js';
import { normalizeToolRef } from '../../_helpers/flows-tool-ref.js';
import { isMcpToolRegistryItem, parseMcpToolIdToNodeConfig } from '../../_helpers/flows-mcp-tool-registry.js';
import { sanitizeToolName } from '@platform/lib/utils/sanitize-tool-name.js';
import { panelShellStyles } from '@platform/lib/styles/shared/panel-shell.styles.js';
import { buildPromptVariableContext } from '../../_helpers/prompt-variable-catalog.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';
import {
    buildExecutionStatePreview,
    collectStatePathsFromDataflow,
} from '@platform/lib/variables/variable-refs.js';

const REACT_LOOP_MODES = Object.freeze(['auto', 'explicit']);

const DEFAULT_STRUCTURED_OUTPUT_SCHEMA = Object.freeze({
    type: 'object',
    properties: {
        answer: {
            type: 'string',
            description: 'Final reply text for the user.',
        },
        tags: {
            type: 'array',
            items: { type: 'string' },
            description: 'Short labels classifying the reply.',
        },
        score: {
            type: 'number',
            description: 'Numeric score (e.g. confidence 0–1).',
        },
    },
    required: ['answer', 'tags', 'score'],
    additionalProperties: false,
});

function _isUnsetOutputSchema(schema: unknown) {
    if (schema == null || typeof schema !== 'object') {
        return true;
    }
    return Object.keys(schema).length === 0;
}

function _cloneDefaultStructuredOutputSchema() {
    return JSON.parse(JSON.stringify(DEFAULT_STRUCTURED_OUTPUT_SCHEMA));
}

function _toolListEntryKey(t: unknown) {
    if (typeof t === 'string') {
        return `tool:${t}`;
    }
    if (!isPlainObject(t)) {
        return '';
    }
    const id = t.tool_id;
    if (typeof id !== 'string' || id.length === 0) {
        return '';
    }
    if (t.node_type === 'flow') {
        return `flow:${id}`;
    }
    return `tool:${id}`;
}

function _appendPickerDetailToTools(detail: unknown, tools: unknown[], existingKeys: Set<string>) {
    if (!isPlainObject(detail)) {
        return;
    }
    if (typeof detail.tool_id !== 'string' || detail.tool_id.length === 0) {
        return;
    }
    const toolId = detail.tool_id;
    const kind = detail.kind === 'flow' ? 'flow' : 'tool';
    const toolKey = kind === 'flow' ? `flow:${toolId}` : `tool:${toolId}`;
    if (existingKeys.has(toolKey)) {
        return;
    }
    existingKeys.add(toolKey);
    if (kind === 'flow') {
        const item = isPlainObject(detail.item) ? detail.item : null;
        if (item === null || !isPlainObject(item.parameters_schema)) {
            throw new Error('flows-llm-node-editor: flow picker item requires parameters_schema');
        }
        tools.push({
            tool_id: toolId,
            node_type: 'flow',
            flow_id: toolId,
            branch_id: 'default',
            call_type: 'call',
            name: typeof item.title === 'string' && item.title.length > 0 ? item.title : toolId,
            description: typeof item.description === 'string' ? item.description : '',
            parameters_schema: structuredClone(item.parameters_schema),
        });
        return;
    }
    const item = isPlainObject(detail.item) ? detail.item : null;
    const ref: Record<string, unknown> = (item !== null && isMcpToolRegistryItem(item)) || toolId.startsWith('mcp:')
        ? _mcpToolRefFromPicker(toolId, item)
        : { tool_id: toolId };
    if (
        item !== null
        && typeof item.code === 'string'
        && item.code.length > 0
        && typeof item.language === 'string'
        && item.language.length > 0
    ) {
        ref.language = item.language;
    }
    tools.push(ref);
}

function catalogRow(catalog: readonly unknown[], resourceId: string): Record<string, unknown> | null {
    for (const row of catalog) {
        if (!isPlainObject(row)) continue;
        if (row.resource_id === resourceId) return row;
    }
    return null;
}

function _mcpToolRefFromPicker(toolId: string, item: unknown): Record<string, unknown> {
    const ref: Record<string, unknown> = {
        tool_id: toolId,
        node_type: 'mcp',
        code_mode: 'mcp_tool',
    };
    if (isPlainObject(item)) {
        for (const key of ['name', 'title', 'description', 'parameters_schema', 'tags', 'react_role']) {
            if (item[key] !== undefined && item[key] !== null) {
                ref[key] = item[key];
            }
        }
    }
    let serverId = isPlainObject(item) && typeof item.mcp_server_id === 'string' ? item.mcp_server_id : '';
    let toolName = isPlainObject(item) && typeof item.mcp_tool_name === 'string' ? item.mcp_tool_name : '';
    if ((serverId.length === 0 || toolName.length === 0) && toolId.startsWith('mcp:')) {
        const parsed = parseMcpToolIdToNodeConfig(toolId);
        if (serverId.length === 0) {
            serverId = parsed.server_id;
        }
        if (toolName.length === 0) {
            toolName = parsed.tool_name;
        }
    }
    if (serverId.length > 0) {
        ref.mcp_server_id = serverId;
    }
    if (toolName.length > 0) {
        ref.mcp_tool_name = toolName;
    }
    return ref;
}

export class FlowsLlmNodeEditor extends PlatformElement {
    static override properties: PropertyDeclarations = {
        nodeId: { type: String },
        flowId: { type: String },
        branchId: { type: String },
        nodeConfig: { type: Object },
        flowNodeType: { type: String },
        flowVariables: { type: Object },
        graphNodes: { type: Array },
        previewExecutionState: { type: Object },
        dataflowNode: { type: Object },
        embedded: { type: Boolean, reflect: true },
        focusMode: { type: Boolean, reflect: true },
        focusSection: { type: String },
        _memoryPicker: { state: true },
        _memoryCatalog: { state: true },
        _creatingMemory: { state: true },
        _memoryExpanded: { state: true },
        _memoryDetachConfirm: { state: true },
        _memoryPulse: { type: Object, state: true },
    }
    declare nodeId: string;
    declare flowId: string;
    declare branchId: string;
    declare nodeConfig: Record<string, unknown> | null;
    declare flowNodeType: string;
    declare flowVariables: Record<string, unknown> | null;
    declare graphNodes: unknown[] | null;
    declare previewExecutionState: Record<string, unknown> | null;
    declare dataflowNode: Record<string, unknown> | null;
    declare embedded: boolean;
    declare focusMode: boolean;
    declare focusSection: string;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        panelShellStyles,
        css`
            :host {
                display: block; height: 100%; min-height: 0;
            }
            .stack {
                display: flex; flex-direction: column;
                gap: var(--space-5);
            }
            :host([focusMode]) .stack.focus-prompt {
                flex: 1;
                min-height: 0;
                height: 100%;
            }
            :host([focusMode]) .stack.focus-prompt platform-markdown-editor {
                flex: 1;
                min-height: 0;
                height: 100%;
            }
            .stack.focus-stage {
                animation: agent-focus-fade 200ms ease-out;
            }
            @keyframes agent-focus-fade {
                from { opacity: 0; transform: translateY(6px); }
                to { opacity: 1; transform: translateY(0); }
            }
            .block { display: flex; flex-direction: column; gap: var(--space-2); }
            .block-title {
                display: inline-flex;
                align-items: center;
                gap: var(--space-1);
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
                color: var(--text-secondary);
                margin: 0;
            }
            .block-title-text {
                min-width: 0;
            }
            .block-card {
                gap: var(--space-3);
                padding: var(--space-3);
            }
            :host([focusMode]) .block-card.content-panel {
                overflow: visible;
            }
            .block-hint {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
            }
            .row { display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; }
            label { font-size: var(--text-sm); color: var(--text-secondary); }
            select, input {
                padding: var(--space-2);
                border-radius: var(--radius-md);
                border: 1px solid var(--border-subtle);
                background: var(--bg-elevated);
                color: var(--text-primary); font: inherit;
            }
            .chip {
                display: inline-flex; align-items: center; gap: 5px;
                min-height: calc(var(--control-height-dense) + 6px);
                box-sizing: border-box;
                padding: 3px 5px 3px var(--space-2);
                font-size: var(--text-sm);
                background: var(--accent-subtle); color: var(--accent);
                border-radius: var(--radius-full);
                cursor: pointer;
            }
            .chip .chip-label { min-width: 0; }
            .chip-local {
                background: color-mix(in srgb, var(--success) 14%, transparent);
                color: var(--success);
                outline: 1px solid color-mix(in srgb, var(--success) 30%, transparent);
                outline-offset: -1px;
            }
            .chip-device-badge {
                font-size: 10px;
                font-weight: var(--font-semibold, 600);
                line-height: 1;
                padding: 3px 6px;
                border-radius: var(--radius-full);
                background: color-mix(in srgb, var(--success) 18%, transparent);
                text-transform: uppercase;
                letter-spacing: 0.04em;
            }
            .chip platform-icon,
            .chip platform-icon[colored] { flex-shrink: 0; }
            .chip platform-button {
                flex: 0 0 auto;
            }
            .add-tools { display: flex; gap: var(--space-2); flex-wrap: wrap; }
            .filter-list {
                display: grid;
                grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
                gap: var(--space-2);
                max-height: 180px;
                overflow-y: auto;
                min-width: 0;
            }
            .filter-list platform-field {
                min-width: 0;
            }
            .filter-row { display: flex; align-items: center; gap: var(--space-2); font-size: var(--text-sm); }
            .toggle { display: inline-flex; gap: var(--space-1); }
            .toggle button {
                padding: var(--space-2) var(--space-3);
                background: var(--bg-elevated);
                color: var(--text-secondary);
                border: 1px solid var(--border-subtle);
                border-radius: var(--radius-md);
                font-size: var(--text-sm);
                cursor: pointer;
                transition: background var(--motion-duration-micro), color var(--motion-duration-micro), border-color var(--motion-duration-micro);
            }
            .toggle button[active] {
                background: var(--accent-subtle);
                color: var(--accent);
                border-color: var(--accent);
            }
            .react-composite-row {
                display: flex;
                flex-wrap: wrap;
                align-items: stretch;
                gap: var(--space-3);
            }
            .react-composite-row > platform-field {
                min-width: 0;
            }
            .react-field-grow {
                flex: 1 1 160px;
            }
            .react-field-tight {
                flex: 0 1 112px;
            }
            .react-exit-strict-row {
                display: grid;
                grid-template-columns: minmax(0, 1fr) auto;
                gap: var(--space-3);
                align-items: center;
            }
            .react-exit-strict-row platform-field {
                min-width: 0;
            }
            .react-exit-strict-row platform-switch {
                max-width: min(100%, 320px);
            }
            .memory-empty-card {
                display: flex; flex-direction: column; align-items: flex-start;
                gap: var(--space-1);
                width: 100%;
                padding: var(--space-3);
                border: 1px dashed var(--accent);
                border-radius: var(--radius-md);
                background: var(--accent-subtle);
                color: var(--text-primary);
                cursor: pointer;
                font: inherit;
                text-align: left;
            }
            .memory-empty-card:hover {
                border-style: solid;
                background: var(--accent-subtle-hover, var(--accent-subtle));
            }
            .memory-empty-title {
                display: inline-flex; align-items: center; gap: var(--space-2);
                font-size: var(--text-sm); font-weight: 600; color: var(--accent);
            }
            .memory-empty-body {
                font-size: var(--text-sm); color: var(--text-secondary);
            }
            .memory-card + .memory-card, flows-memory-catalog {
                border-top: 1px solid var(--border-default);
                padding-top: var(--space-3);
            }
            .focus-stage .memory-block { width: min(100%, 52rem); margin-inline: auto; }
            .memory-list { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--space-3); min-width: 0; }
            [data-memory-catalog] { justify-self: start; }
            .memory-options {
                display: grid; gap: var(--space-2);
                grid-template-columns: repeat(auto-fit, minmax(min(100%, 17rem), 1fr));
            }
            .memory-options [data-memory-catalog] { justify-self: stretch; }
            .memory-empty-card[data-memory-catalog] {
                background: var(--bg-secondary); border: 1px solid var(--border-default);
            }
            .memory-empty-card[data-memory-catalog]:hover { border-color: var(--accent); }
            .memory-empty-card:focus-visible { outline: var(--focus-outline); }
            .memory-card {
                min-width: 0;
                display: flex; flex-direction: column; gap: var(--space-2);
            }
            .memory-card-head {
                display: flex; align-items: center; gap: var(--space-2);
                min-width: 0;
            }
            .memory-brain {
                color: var(--accent);
                flex: none;
            }
            .memory-brain-inherited {
                color: var(--text-secondary);
            }
            .memory-card-namespace {
                font-size: var(--text-sm); font-weight: 600; color: var(--text-primary);
                overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
            }
            .memory-card-status {
                font-size: var(--text-sm); color: var(--text-secondary);
            }
            .memory-card-actions {
                display: flex; flex-wrap: wrap; gap: var(--space-2);
            }
            .memory-detach-confirm {
                color: var(--error);
            }
            .memory-full-editor {
                margin-top: var(--space-2);
                border-top: 1px solid var(--border-default);
                padding-top: var(--space-2);
            }
        `,
    ];
    private _editor: ControllerFor<'flows/editor'>;
    private readonly _resourceItems;
    private _agentSkills: ResourceController;
    private _llmContextParent: OpController;
    private _memoryAggregateOp: ControllerFor<'crm/entity_aggregate'> | null;
    private _branchResourcesSlice: SelectController<Record<string, unknown> | null>;
    private _branchDataSlice: SelectController<Record<string, unknown> | null>;
    private _pendingFromCanvas: SelectController<{ pendingNodeToolId: string | null; selectedNodeId: string | null }>;
    private _parentContextFingerprint: string;
    private declare _memoryPicker: boolean;
    private declare _creatingMemory: boolean;
    private declare _memoryCatalog: MemoryCatalog | null;
    private declare _memoryExpanded: string;
    private declare _memoryDetachConfirm: string;
    private declare _memoryPulse: Record<string, number> | 'failed' | null;
    private _memoryPulseLoadedFor: string;

    constructor() {
        super();
        this.nodeId = '';
        this.flowId = '';
        this.branchId = '';
        this.nodeConfig = null;
        this.flowNodeType = 'llm_node';
        this.flowVariables = null;
        this.graphNodes = null;
        this.previewExecutionState = null;
        this.dataflowNode = null;
        this.embedded = false;
        this.focusMode = false;
        this.focusSection = 'prompt';
        this._editor = this.useOp('flows/editor');
        this._resourceItems = this.select(resourcesBundleResource.selectors.all);
        this._agentSkills = this.useResource('flows/agent_skills', { autoload: true });
        this._llmContextParent = this.useOp('flows/llm_context_resolve_parent');
        this._memoryAggregateOp = null;
        this._parentContextFingerprint = '';
        this._memoryPicker = false;
        this._memoryCatalog = null;
        this._creatingMemory = false;
        this._memoryExpanded = '';
        this._memoryDetachConfirm = '';
        this._memoryPulse = null;
        this._memoryPulseLoadedFor = '';
        this._branchResourcesSlice = this.select((s) => {
            const editor = s.flowsEditor;
            if (!isPlainObject(editor) || !isPlainObject(editor.branchData) || !isPlainObject(editor.branchData.resources)) {
                return null;
            }
            return editor.branchData.resources;
        });
        this._branchDataSlice = this.select((s) => {
            const editor = s.flowsEditor;
            if (!isPlainObject(editor) || !isPlainObject(editor.branchData)) {
                return null;
            }
            return editor.branchData;
        });
        this._pendingFromCanvas = this.select((s) => {
            const ed = s.flowsEditor;
            if (!isPlainObject(ed)) {
                return { pendingNodeToolId: null, selectedNodeId: null };
            }
            const p = ed.pendingNodeToolId;
            const pendingNodeToolId = typeof p === 'string' && p.length > 0 ? p : null;
            const sid = ed.selectedNodeId;
            const selectedNodeId = typeof sid === 'string' && sid.length > 0 ? sid : null;
            return { pendingNodeToolId, selectedNodeId };
        });
    }

    override willUpdate(changedProperties: PropertyValues): void {
        super.willUpdate(changedProperties);
        this._scheduleParentContextRefresh();
        this._scheduleMemoryPulseRefresh();
    }

    override updated(changedProperties: PropertyValues): void {
        super.updated(changedProperties);
        this._consumePendingCanvasTool();
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this._scheduleParentContextRefresh();
    }

    _parentContextPayload() {
        const keyRaw = this.nodeConfig?.llm_context_resource_key;
        const key = typeof keyRaw === 'string' && keyRaw.length > 0 ? keyRaw : null;
        const branchResources = this._branchResourcesSlice.value;
        const flow_resources = isPlainObject(branchResources) ? branchResources : {};
        const nodeRes = this.nodeConfig?.resources;
        const node_resources = isPlainObject(nodeRes) ? nodeRes : {};
        return {
            llm_context_resource_key: key,
            flow_resources,
            node_resources,
        };
    }

    _scheduleParentContextRefresh() {
        const payload = this._parentContextPayload();
        const fingerprint = JSON.stringify(payload);
        if (fingerprint === this._parentContextFingerprint) {
            return;
        }
        this._parentContextFingerprint = fingerprint;
        void this._llmContextParent.run(payload);
    }

    _parentContextResolved() {
        const result = this._llmContextParent.lastResult;
        if (!isPlainObject(result) || !isPlainObject(result.resolved)) {
            return {};
        }
        return result.resolved;
    }

    _parentContextProfiles() {
        const result = this._llmContextParent.lastResult;
        if (!isPlainObject(result) || !Array.isArray(result.profiles)) {
            return [];
        }
        return result.profiles;
    }

    _parentContextBudgets() {
        const result = this._llmContextParent.lastResult;
        if (!isPlainObject(result) || !Array.isArray(result.budgets)) {
            return [];
        }
        return result.budgets;
    }

    _consumePendingCanvasTool() {
        const { pendingNodeToolId, selectedNodeId } = this._pendingFromCanvas.value;
        if (pendingNodeToolId === null) return;
        if (selectedNodeId !== this.nodeId) return;
        if (typeof this.nodeId !== 'string' || this.nodeId.length === 0) return;
        const tools = Array.isArray(this.nodeConfig?.tools) ? this.nodeConfig.tools : [];
        let toolRef = null;
        for (const t of tools) {
            if (typeof t === 'string') {
                if (t === pendingNodeToolId) {
                    toolRef = { tool_id: t };
                    break;
                }
            } else if (isPlainObject(t) && t.tool_id === pendingNodeToolId) {
                toolRef = t;
                break;
            }
        }
        this._editor.clearPendingNodeTool({});
        if (toolRef !== null) {
            this._onEditTool(toolRef);
        }
    }

    _emitPatch(patch: Record<string, unknown>) {
        this.emit('change', { nodeId: this.nodeId, patch });
    }

    _commitModalPatch(patch: Record<string, unknown>) {
        const state = this._editor.state;
        const branchData = state?.branchData;
        const nodes = isPlainObject(branchData) && isPlainObject(branchData.nodes) ? { ...branchData.nodes } : null;
        const node = nodes?.[this.nodeId];
        if (!isPlainObject(branchData) || nodes === null || !isPlainObject(node)) {
            if (this.isConnected) {
                this._emitPatch(patch);
                return;
            }
            throw new Error('flows-llm-node-editor: modal patch requires active editor node');
        }
        nodes[this.nodeId] = { ...node, ...patch };
        const next = { ...branchData, nodes };
        this._editor.updateBranchData({ data: next });
    }

    _onPromptChange(e: CustomEvent) {
        const value = typeof e.detail?.value === 'string' ? e.detail.value : '';
        this._emitPatch({ prompt: value });
    }

    _onNameChange(e: CustomEvent) {
        const value = typeof e.detail?.value === 'string' ? e.detail.value.trim() : '';
        if (value.length === 0) {
            this.requestUpdate();
            return;
        }
        this._emitPatch({ name: value });
    }

    _renderNameField() {
        const name = typeof this.nodeConfig?.name === 'string' ? this.nodeConfig.name : '';
        return html`
            <platform-field
                type="string"
                mode="edit"
                pill-density="compact"
                .label=${this.t('base_node_editor.name')}
                .hint=${this.t('base_node_editor.name_hint')}
                .placeholder=${this.t('base_node_editor.name_placeholder')}
                .value=${name}
                @change=${this._onNameChange}
            ></platform-field>
        `;
    }

    _llmCapabilityOptions() {
        const capabilities = [
            'llm_chat',
            'llm_summarize',
            'llm_format_markdown',
            'llm_codegen',
            'llm_vision',
            'image_gen',
            'image_edit',
        ] as const;
        return {
            values: capabilities.map((value) => ({
                value,
                label: this.t(`llm_node_editor.capability_${value}`),
            })),
        };
    }

    _onLlmCapabilityChange(e: CustomEvent) {
        const value = typeof e.detail?.value === 'string' ? e.detail.value : '';
        if (value.length === 0) {
            return;
        }
        this._emitPatch({ llm_capability: value });
    }

    _onModelSelectionChange(e: CustomEvent) {
        const { llm } = asObject(this.nodeConfig);
        this._emitPatch({ llm: { ...(isPlainObject(llm) ? llm : {}), allow_model_selection: e.detail.value === true } });
    }

    _onLlmConfigChange(e: CustomEvent) {
        const cfg = e.detail?.config && typeof e.detail.config === 'object' ? e.detail.config : null;
        if (cfg === null) return;
        const key = this._currentLlmResourceKey();
        const stripped = { ...cfg };
        const permission = this._llmConfigForEditor().allow_model_selection;
        if (typeof permission === 'boolean') {
            stripped.allow_model_selection = permission && modelChoice(stripped) === 'auto';
        }
        delete stripped.llm_resource_key;
        const merged = key.length > 0 ? { ...stripped, llm_resource_key: key } : stripped;
        const isEmpty = Object.keys(merged).length === 0;
        this._emitPatch({ llm: isEmpty ? null : merged });
    }

    _onLlmContextChange(e: CustomEvent) {
        const cfg = e.detail?.config && typeof e.detail.config === 'object' ? e.detail.config : null;
        if (cfg === null) return;
        const isEmpty = Object.keys(cfg).length === 0;
        this._emitPatch({ llm_context: isEmpty ? null : cfg });
    }

    _clearLlmContext() {
        this._emitPatch({ llm_context: null });
    }

    _onLlmContextResourceChange(e: CustomEvent) {
        const value = typeof e.detail?.value === 'string' ? e.detail.value.trim() : '';
        this._emitPatch({ llm_context_resource_key: value.length > 0 ? value : null });
    }

    _flowBranchResources() {
        const st = asObject(this._editor.state);
        const bd = st.branchData;
        if (!isPlainObject(bd) || !isPlainObject(bd.resources)) {
            return {};
        }
        return bd.resources;
    }

    _branchRefIsLlmContext(refRaw: unknown, catalog: readonly unknown[]) {
        if (!isPlainObject(refRaw)) {
            return false;
        }
        const inlineType = typeof refRaw.resource_type === 'string' ? refRaw.resource_type.trim() : '';
        if (inlineType === 'llm_context') {
            return true;
        }
        const rid = typeof refRaw.resource_id === 'string' ? refRaw.resource_id.trim() : '';
        if (rid.length === 0) {
            return false;
        }
        const def = catalogRow(catalog, rid);
        return def !== null && def.resource_type === 'llm_context';
    }

    _llmContextResourceLabel(key: string, refRaw: unknown, catalog: readonly unknown[]) {
        const rid = isPlainObject(refRaw) && typeof refRaw.resource_id === 'string'
            ? refRaw.resource_id.trim()
            : '';
        const inlineName = isPlainObject(refRaw) && typeof refRaw.name === 'string'
            ? refRaw.name.trim()
            : '';
        const def = rid.length > 0 ? catalogRow(catalog, rid) : null;
        const title = def && typeof def.name === 'string' && def.name.length > 0
            ? def.name.trim()
            : (inlineName.length > 0 ? inlineName : (rid.length > 0 ? rid : key));
        return title === key ? `${key} · llm_context` : `${title} · llm_context · ${key}`;
    }

    _llmContextResourceOptions() {
        const values = [{ value: '', label: this.t('llm_node_editor.context_resource_auto') }];
        const catalog = this._resourceItems.value;
        const flowRes = this._flowBranchResources();
        const nodeResources = this.nodeConfig?.resources && typeof this.nodeConfig.resources === 'object'
            ? this.nodeConfig.resources
            : {};
        const seen = new Set();

        for (const [key, ref] of Object.entries(flowRes)) {
            if (typeof key !== 'string' || key.length === 0 || seen.has(key)) {
                continue;
            }
            if (!this._branchRefIsLlmContext(ref, catalog)) {
                continue;
            }
            seen.add(key);
            values.push({ value: key, label: this._llmContextResourceLabel(key, ref, catalog) });
        }

        for (const [key, ref] of Object.entries(nodeResources)) {
            if (typeof key !== 'string' || key.length === 0 || seen.has(key)) {
                continue;
            }
            if (!this._branchRefIsLlmContext(ref, catalog)) {
                continue;
            }
            seen.add(key);
            values.push({ value: key, label: this._llmContextResourceLabel(key, ref, catalog) });
        }

        return { values };
    }

    _currentLlmResourceKey() {
        const lm = this.nodeConfig?.llm;
        if (!isPlainObject(lm)) {
            return '';
        }
        const raw = lm.llm_resource_key;
        return typeof raw === 'string' ? raw.trim() : '';
    }

    _llmConfigForEditor() {
        const cfg = asObject(this.nodeConfig);
        const llm = isPlainObject(cfg.llm) ? cfg.llm : {};
        const { llm_resource_key: _drop, ...rest } = llm;
        return rest;
    }

    _modelResource(key: string) {
        const items = this._resourceItems.value;
        const resources: Record<string, unknown> = { ...this._flowBranchResources() };
        for (const [id, ref] of Object.entries(asObject(this.nodeConfig?.resources))) {
            if (id in resources && isPlainObject(ref) && ref.resource_id === id && !ref.config) continue;
            resources[id] = ref;
        }
        const state = { branchData: { resources } };
        const resolve = (id: string) => resolveResourceForPanel(id, state, items)?.resource;
        if (key) return resolve(key);
        const candidates = Object.keys(resources).map(resolve).filter(item => item?.resource_type === 'llm');
        return candidates.length === 1 ? candidates[0] : undefined;
    }

    _filterMode() {
        const f = this.nodeConfig?.messages_filter;
        if (Array.isArray(f)) return 'custom';
        if (f === 'own') return 'own';
        return 'all';
    }

    _onFilterMode(mode: string) {
        if (mode === 'all' || mode === 'own') {
            this._emitPatch({ messages_filter: mode });
            return;
        }
        const current = Array.isArray(this.nodeConfig?.messages_filter) ? this.nodeConfig.messages_filter : [];
        this._emitPatch({ messages_filter: current.length > 0 ? current : [this.nodeId] });
    }

    _onFilterToggleChecked(nodeId: string, checked: unknown) {
        const current = Array.isArray(this.nodeConfig?.messages_filter) ? this.nodeConfig.messages_filter : [];
        let next;
        if (checked === true) {
            next = current.includes(nodeId) ? current : [...current, nodeId];
        } else {
            next = current.filter((id) => id !== nodeId);
        }
        if (next.length === 0) {
            this._emitPatch({ messages_filter: 'all' });
            return;
        }
        this._emitPatch({ messages_filter: next });
    }

    _onOutputModeToggle(mode: string) {
        const next = mode === 'structured';
        const current = Boolean(this.nodeConfig?.structured_output);
        if (next === current) return;
        if (next && _isUnsetOutputSchema(this.nodeConfig?.output_schema)) {
            this._emitPatch({
                structured_output: true,
                output_schema: _cloneDefaultStructuredOutputSchema(),
            });
            return;
        }
        this._emitPatch({ structured_output: next });
    }

    _onOutputSchemaChange(e: CustomEvent) {
        e.stopPropagation();
        const detail = e.detail;
        if (!detail || typeof detail !== 'object' || !('valid' in detail)) {
            throw new Error('flows-llm-node-editor: schema-change detail');
        }
        if (detail.valid !== true) {
            return;
        }
        this._emitPatch({ output_schema: detail.value });
    }

    _reactPatch(patch: Record<string, unknown>) {
        const currentRaw = this.nodeConfig?.react;
        const current = isPlainObject(currentRaw) ? currentRaw : {};
        const next = { ...current, ...patch };
        this._emitPatch({ react: next });
    }

    _onReactLoopMode(e: CustomEvent) {
        const d = e.detail;
        if (d === null || typeof d !== 'object') {
            throw new Error('flows-llm-node-editor: react.loop_mode change detail');
        }
        if (!('value' in d)) {
            throw new Error('flows-llm-node-editor: react.loop_mode detail.value');
        }
        const v = d.value;
        if (typeof v !== 'string') {
            throw new Error('flows-llm-node-editor: react.loop_mode string required');
        }
        this._reactPatch({ loop_mode: v });
    }

    _onReactMaxIter(e: CustomEvent) {
        const d = e.detail;
        if (d === null || typeof d !== 'object') {
            throw new Error('flows-llm-node-editor: react.max_iterations change detail');
        }
        if (!('value' in d)) {
            throw new Error('flows-llm-node-editor: react.max_iterations detail.value');
        }
        const v = d.value;
        if (v === null) {
            return;
        }
        if (typeof v !== 'number' || !Number.isFinite(v)) {
            throw new Error('flows-llm-node-editor: react.max_iterations number required');
        }
        this._reactPatch({ max_iterations: Math.floor(v) });
    }

    _onReactExitTool(e: CustomEvent) {
        const d = e.detail;
        if (d === null || typeof d !== 'object') {
            throw new Error('flows-llm-node-editor: react.exit_tool change detail');
        }
        if (!('value' in d)) {
            throw new Error('flows-llm-node-editor: react.exit_tool detail.value');
        }
        const v = d.value;
        if (typeof v !== 'string') {
            throw new Error('flows-llm-node-editor: react.exit_tool string required');
        }
        this._reactPatch({ exit_tool: v });
    }

    _onReactStrict(e: CustomEvent) {
        const v = e.detail && typeof e.detail === 'object' && 'value' in e.detail ? e.detail.value : undefined;
        if (typeof v !== 'boolean') {
            throw new Error('react strict: expected platform-switch change detail.value boolean');
        }
        this._reactPatch({ strict: v });
    }

    _onReactReminder(e: CustomEvent) {
        const d = e.detail;
        if (d === null || typeof d !== 'object') {
            throw new Error('flows-llm-node-editor: react.reminder change detail');
        }
        if (!('value' in d)) {
            throw new Error('flows-llm-node-editor: react.reminder detail.value');
        }
        const v = d.value;
        if (typeof v !== 'string') {
            throw new Error('flows-llm-node-editor: react.reminder string required');
        }
        this._reactPatch({ reminder_message: v });
    }

    _onPickTool() {
        this.openModal('flows.tool_picker', {
            pickMode: 'all',
            onPick: (detail: unknown) => {
                const tools = Array.isArray(this.nodeConfig?.tools) ? [...this.nodeConfig.tools] : [];
                const existingKeys = new Set(tools.map((t) => _toolListEntryKey(t)));
                _appendPickerDetailToTools(detail, tools, existingKeys);
                // Modal stack updates may recreate the editor surface before
                // the picker callback runs. Commit through the shared editor
                // resource so the selected tool cannot be lost with a detached
                // custom element's bubbling `change` event.
                this._commitModalPatch({ tools });
            },
            onPickBatch: (detail: unknown) => {
                if (!isPlainObject(detail) || !Array.isArray(detail.items)) {
                    return;
                }
                const picked = detail.items;
                const tools = Array.isArray(this.nodeConfig?.tools) ? [...this.nodeConfig.tools] : [];
                const existingKeys = new Set(tools.map((t) => _toolListEntryKey(t)));
                for (const item of picked) {
                    if (!isPlainObject(item) || typeof item.tool_id !== 'string' || item.tool_id.length === 0) {
                        continue;
                    }
                    _appendPickerDetailToTools(
                        {
                            kind: 'tool',
                            tool_id: item.tool_id,
                            item,
                        },
                        tools,
                        existingKeys,
                    );
                }
                this._commitModalPatch({ tools });
            },
        });
    }

    _agentSkillLabel(agentSkillId: unknown) {
        const id = typeof agentSkillId === 'string' ? agentSkillId : '';
        if (id.length === 0) {
            return '';
        }
        const item = this._agentSkills.byId?.[id];
        if (item && typeof item.name === 'string' && item.name.length > 0) {
            return item.name;
        }
        const fromList = Array.isArray(this._agentSkills.items)
            ? this._agentSkills.items.find((skill) => isPlainObject(skill) && skill.agent_skill_id === id)
            : null;
        if (fromList && typeof fromList.name === 'string' && fromList.name.length > 0) {
            return fromList.name;
        }
        return id;
    }

    _onPickAgentSkills() {
        const attached = Array.isArray(this.nodeConfig?.agent_skills)
            ? this.nodeConfig.agent_skills.filter((id) => typeof id === 'string' && id.length > 0)
            : [];
        this.openModal('flows.agent_skill_picker', {
            excludeIds: attached,
            onPickBatch: (items: unknown) => {
                if (!Array.isArray(items)) {
                    return;
                }
                const next = [...attached];
                const seen = new Set(next);
                for (const item of items) {
                    if (!isPlainObject(item) || typeof item.agent_skill_id !== 'string') continue;
                    const id = item.agent_skill_id;
                    if (id.length === 0 || seen.has(id)) {
                        continue;
                    }
                    seen.add(id);
                    next.push(id);
                }
                this._emitPatch({ agent_skills: next });
            },
        });
    }

    _onRemoveAgentSkill(agentSkillId: string) {
        const attached = Array.isArray(this.nodeConfig?.agent_skills)
            ? this.nodeConfig.agent_skills.filter((id) => typeof id === 'string' && id.length > 0)
            : [];
        this._emitPatch({
            agent_skills: attached.filter((id) => id !== agentSkillId),
        });
    }

    _onEditAgentSkill(agentSkillId: unknown) {
        const id = typeof agentSkillId === 'string' ? agentSkillId.trim() : '';
        if (id.length === 0) {
            throw new Error('flows-llm-node-editor: agentSkillId required');
        }
        this.openModal('flows.agent_skill_edit', {
            agentSkillId: id,
            onDuplicated: (duplicated: unknown) => {
                if (!isPlainObject(duplicated)) return;
                const fromId = duplicated.fromId;
                const toId = duplicated.toId;
                if (typeof fromId !== 'string' || typeof toId !== 'string') {
                    return;
                }
                if (fromId.length === 0 || toId.length === 0 || fromId === toId) {
                    return;
                }
                const attached = Array.isArray(this.nodeConfig?.agent_skills)
                    ? this.nodeConfig.agent_skills.filter((sid) => typeof sid === 'string' && sid.length > 0)
                    : [];
                this._emitPatch({
                    agent_skills: replaceAttachedAgentSkillId(attached, fromId, toId),
                });
            },
        });
    }

    _renderAgentSkillsSection() {
        if (this.nodeConfig?.structured_output) return '';
        const skills = Array.isArray(this.nodeConfig?.agent_skills)
            ? this.nodeConfig.agent_skills.filter((id) => typeof id === 'string' && id.length > 0)
            : [];
        return html`
            <section class="block">
                ${this._sectionHeading(
                    this.t('llm_node_editor.section_agent_skills'),
                    'llm_node_editor.agent_skills_section_help',
                )}
                <div class="block-card content-panel">
                    <div class="row">
                        ${skills.map((skillId) => html`
                            <span
                                class="chip"
                                role="button"
                                tabindex="0"
                                @click=${() => this._onEditAgentSkill(skillId)}
                                @keydown=${(e: KeyboardEvent) => {
                                    if (e.key === 'Enter' || e.key === ' ') {
                                        e.preventDefault();
                                        this._onEditAgentSkill(skillId);
                                    }
                                }}
                            >
                                <platform-icon name=${AGENT_SKILL_ICON} size="14"></platform-icon>
                                <span class="chip-label">${this._agentSkillLabel(skillId)}</span>
                                <platform-button
                                    variant="ghost"
                                    icon-only
                                    density="compact"
                                    aria-label=${this.t('llm_node_editor.agent_skills_remove')}
                                    @click=${(e: Event) => {
                                        e.stopPropagation();
                                        this._onRemoveAgentSkill(skillId);
                                    }}
                                >
                                    <platform-icon name="x" size="12"></platform-icon>
                                </platform-button>
                            </span>
                        `)}
                    </div>
                    <div class="add-tools">
                        <platform-button variant="secondary" density="compact" @click=${this._onPickAgentSkills}>
                            <platform-icon name="plus"></platform-icon>
                            ${this.t('llm_node_editor.agent_skills_add')}
                        </platform-button>
                        <platform-button variant="ghost" density="compact" @click=${() => this.navigate('agent_skills')}>
                            ${this.t('llm_node_editor.agent_skills_manage')}
                        </platform-button>
                    </div>
                </div>
            </section>
        `;
    }

    _sectionHeading(label: string, hintKey: string, docHref = '/documentation/scenarios/flows/configure-agent-answers/') {
        return html`
            <h4 class="block-title">
                <span class="block-title-text">${label}</span>
                <platform-help-hint
                    .label=${this.t('help_hints.open_help')}
                    .summary=${label}
                    .details=${this.t(hintKey)}
                    .docHref=${docHref}
                    .docLabel=${this.t('help_hints.open_scenario')}
                ></platform-help-hint>
            </h4>
        `;
    }

    _onEditTool(toolRef: unknown) {
        const { tool_id: toolId, raw } = normalizeToolRef(toolRef);
        const st = asObject(this._editor.state);
        const skillsData = isPlainObject(st.branchData) ? st.branchData : {};
        const graphNodes = isPlainObject(skillsData.nodes) ? skillsData.nodes : {};
        if (graphNodes[toolId] !== undefined) {
            this._editor.selectNode({ nodeId: toolId });
            return;
        }
        this.openModal('flows.embedded_tool_config', {
            toolRef: raw,
            nodeId: '',
            hostNodeId: this.nodeId,
            onSaved: null,
            focusMode: false,
            flowId: this.flowId,
            branchId: this.branchId,
            onSave: null,
        });
    }

    _toolEntryId(t: unknown) {
        if (typeof t === 'string' && t.length > 0) {
            return t;
        }
        if (isPlainObject(t) && typeof t.tool_id === 'string' && t.tool_id.length > 0) {
            return t.tool_id;
        }
        return '';
    }

    _toolChipVisualMeta(t: unknown) {
        const ref = normalizeVisualToolRef(t);
        if (ref === null) {
            return getNodeTypeMeta('code');
        }
        return getToolRefVisualMeta(ref);
    }

    _onRemoveTool(toolId: string) {
        if (typeof toolId !== 'string' || toolId.length === 0) {
            throw new Error('flows-llm-node-editor: remove tool requires tool_id');
        }
        const tools = Array.isArray(this.nodeConfig?.tools) ? this.nodeConfig.tools : [];
        const next = tools.filter((entry) => {
            if (typeof entry === 'string') {
                return entry !== toolId;
            }
            return entry && entry.tool_id !== toolId;
        });
        this._emitPatch({ tools: next });
    }

    _onToggleFlowToolCallType(toolId: string) {
        if (typeof toolId !== 'string' || toolId.length === 0) {
            throw new Error('flows-llm-node-editor: flow tool call type requires tool_id');
        }
        const tools = Array.isArray(this.nodeConfig?.tools) ? this.nodeConfig.tools : [];
        let changed = false;
        const next = tools.map((entry) => {
            if (!isPlainObject(entry) || entry.tool_id !== toolId || entry.node_type !== 'flow') {
                return entry;
            }
            changed = true;
            return {
                ...entry,
                call_type: entry.call_type === 'handoff' ? 'call' : 'handoff',
            };
        });
        if (!changed) {
            throw new Error(`flows-llm-node-editor: flow tool '${toolId}' not found`);
        }
        this._emitPatch({ tools: next });
    }

    _renderPromptSection() {
        const prompt = typeof this.nodeConfig?.prompt === 'string' ? this.nodeConfig.prompt : '';
        const localVariables = this.nodeConfig?.local_variables;
        const variableContext = buildPromptVariableContext({
            flowVariables: this.flowVariables,
            nodeLocalVariables: isPlainObject(localVariables) ? localVariables : null,
            dataflowNode: this.dataflowNode,
            previewExecutionState: this.previewExecutionState,
        });
        return html`
            <platform-markdown-editor
                .value=${prompt}
                .enableVariables=${true}
                .variables=${variableContext.values}
                .variableCatalog=${variableContext.catalog}
                .statePreview=${buildExecutionStatePreview(this.previewExecutionState)}
                .statePaths=${collectStatePathsFromDataflow(this.dataflowNode)}
                .label=${this.t('llm_node_editor.section_prompt')}
                .hint=${this.t('llm_node_editor.prompt_help')}
                .minHeight=${this.focusMode === true ? 420 : 240}
                @change=${this._onPromptChange}
            ></platform-markdown-editor>
        `;
    }

    _renderLlmSection() {
        void this._branchResourcesSlice.value;
        const resourceKey = this._currentLlmResourceKey();
        const pinned = resourceKey.length > 0;
        const local = this._llmConfigForEditor();
        const mode = modelChoice(local);
        const resource = mode === 'fixed' ? undefined : this._modelResource(resourceKey);
        const inherited = asObject(resource?.config);
        const effective = resource && mode === 'auto' ? inherited : {
            ...local,
            provider: local.provider ?? inherited.provider,
            model: local.model ?? inherited.model,
        };
        const llmForEditor = pinned ? effective : local;
        const choice = modelChoice(effective);
        const capability = this.nodeConfig?.llm_capability;
        const llmCapability = typeof capability === 'string' && capability.length > 0 ? capability : 'llm_chat';
        return html`
            <section class="block">
                ${this._sectionHeading(
                    pinned
                        ? this.t('llm_node_editor.section_llm_from_branch', { id: resourceKey })
                        : this.t('llm_node_editor.section_llm'),
                    'llm_node_editor.llm_section_help',
                )}
                <div class="block-card content-panel">
                    <platform-field
                        type="enum"
                        mode="edit"
                        .label=${this.t('llm_node_editor.capability')}
                        .hint=${this.t('llm_node_editor.capability_hint')}
                        .value=${llmCapability}
                        .config=${this._llmCapabilityOptions()}
                        @change=${this._onLlmCapabilityChange}
                    ></platform-field>
                    ${choice !== 'auto' ? html`
                        <div class="row block-hint" role="status">
                            <platform-icon name=${choice === 'fixed' ? 'lock' : 'info'} size="14"></platform-icon>
                            ${choice === 'fixed'
                                ? html`<strong>${effective.provider} · ${effective.model}</strong> ${this.t('llm_node_editor.model_fixed')}`
                                : this.t('llm_node_editor.model_incomplete')}
                        </div>
                    ` : llmCapability === 'llm_chat' ? html`
                        <platform-field
                            type="boolean"
                            mode="edit"
                            .label=${this.t('llm_node_editor.allow_model_selection')}
                            .hint=${this.t('llm_node_editor.allow_model_selection_hint')}
                            .value=${local.allow_model_selection === true}
                            @change=${this._onModelSelectionChange}
                        ></platform-field>
                    ` : nothing}
                    <flows-llm-config-editor
                        .config=${llmForEditor}
                        .capability=${llmCapability}
                        ?readOnly=${pinned}
                        @change=${pinned ? nothing : this._onLlmConfigChange}
                    ></flows-llm-config-editor>
                </div>
            </section>
        `;
    }

    _renderMessagesFilterSection() {
        const mode = this._filterMode();
        const filterValue = this.nodeConfig?.messages_filter;
        const customList = Array.isArray(filterValue) ? filterValue : [];
        const nodes = Array.isArray(this.graphNodes) ? this.graphNodes : [];
        return html`
            <section class="block">
                ${this._sectionHeading(
                    this.t('llm_node_editor.section_messages_filter'),
                    'llm_node_editor.messages_filter_help',
                )}
                <div class="block-card content-panel">
                    <platform-segmented-control
                        density="compact"
                        .value=${mode}
                        .items=${[
                            { value: 'all', label: this.t('llm_node_editor.messages_filter_all') },
                            { value: 'own', label: this.t('llm_node_editor.messages_filter_own') },
                            { value: 'custom', label: this.t('llm_node_editor.messages_filter_custom') },
                        ]}
                        aria-label=${this.t('llm_node_editor.section_messages_filter')}
                        @change=${(e: CustomEvent) => this._onFilterMode(e.detail.value)}
                    ></platform-segmented-control>
                    ${mode === 'custom' ? html`
                        <div class="filter-list">
                            ${nodes.map((node) => {
                                if (!isPlainObject(node)) {
                                    throw new Error('flows-llm-node-editor: graph node id required');
                                }
                                const nodeId = node.id;
                                if (typeof nodeId !== 'string' || nodeId.length === 0) {
                                    throw new Error('flows-llm-node-editor: graph node id required');
                                }
                                const nodeName = typeof node.name === 'string' && node.name.length > 0 ? node.name : nodeId;
                                return html`
                                <platform-field
                                    type="boolean"
                                    mode="edit"
                                    pill-embed
                                    pill-density="compact"
                                    .label=${`${nodeName} (${nodeId})`}
                                    .value=${customList.includes(nodeId)}
                                    @change=${(e: CustomEvent) => this._onFilterToggleChecked(nodeId, e.detail.value === true)}
                                ></platform-field>
                            `;
                            })}
                        </div>
                    ` : ''}
                </div>
            </section>
        `;
    }

    _memoryAggregate(): ControllerFor<'crm/entity_aggregate'> {
        if (this._memoryAggregateOp === null) {
            this._memoryAggregateOp = this.useOp('crm/entity_aggregate');
        }
        return this._memoryAggregateOp;
    }

    _memoryNodeName() {
        const name = typeof this.nodeConfig?.name === 'string' ? this.nodeConfig.name.trim() : '';
        return name.length > 0 ? name : this.nodeId;
    }

    _memoryBranchData() {
        const data = this._branchDataSlice.value;
        if (!isPlainObject(data)) {
            throw new Error('flows-llm-node-editor: memory attach requires editor branch data');
        }
        return data;
    }

    private _catalogOp?: ControllerFor<'crm/memory_catalog'>;

    async _onAttachMemory() {
        if (this._creatingMemory) return;
        this._creatingMemory = true;
        const id = this.nodeId;
        const catalog = await (this._catalogOp ??= this.useOp('crm/memory_catalog')).run({});
        this._creatingMemory = false;
        if (!this.isConnected || id !== this.nodeId) return;
        if (!catalog) {
            this.toast('flows:memory_catalog.error', { type: 'error' });
            return;
        }
        const result = attachMemoryToNode({
            data: this._memoryBranchData(),
            nodeId: this.nodeId,
            nodeName: this._memoryNodeName(),
            reservedNamespaces: catalog.banks.map(bank => bank.namespace),
        });
        if (result.alreadyAttached) {
            return;
        }
        const nodes = asObject(result.data.nodes);
        const node = asObject(nodes[this.nodeId]);
        this._emitPatch({ resources: asObject(node.resources) });
        this.toast('flows:llm_node_editor.memory_attached_toast', { type: 'success' });
    }

    _selectBank(bank: MemoryPublication | MemoryBankPolicy) {
        const resources = asObject(this.nodeConfig?.resources);
        const inherited = asObject(this._memoryBranchData().resources);
        const key = freeResourceKey({ ...inherited, ...resources });
        const published = 'publication_id' in bank;
        const ref = {
            resource_type: 'agent_memory',
            name: published ? bank.title : bank.namespace,
            config: published ? { publication_id: bank.publication_id } : { namespace: bank.namespace, capture_enabled: false },
        };
        this._emitPatch({ resources: { ...resources, [key]: ref } });
    }

    _onDetachMemory(resourceKey: string) {
        if (this._memoryDetachConfirm !== resourceKey) {
            this._memoryDetachConfirm = resourceKey;
            return;
        }
        this._memoryDetachConfirm = '';
        const result = detachMemoryFromNode({
            data: this._memoryBranchData(),
            nodeId: this.nodeId,
            resourceKey,
        });
        if (result.detached !== true) {
            return;
        }
        const nodes = asObject(result.data.nodes);
        const node = asObject(nodes[this.nodeId]);
        this._memoryExpanded = '';
        this._memoryPulse = null;
        this._memoryPulseLoadedFor = '';
        this._emitPatch({ resources: asObject(node.resources) });
        this.toast('flows:llm_node_editor.memory_detached_toast', { type: 'info' });
    }

    _onMemoryResourceChange(e: CustomEvent, resourceKey: string) {
        const detail = isPlainObject(e.detail) ? e.detail : {};
        if (!isPlainObject(detail.patch)) return;
        const patch = detail.patch;
        const resources = asObject(this.nodeConfig?.resources);
        const current = asObject(resources[resourceKey]);
        const nextResource: Record<string, unknown> = { ...current };
        for (const [key, value] of Object.entries(patch)) {
            if (key === 'config' && isPlainObject(value)) {
                nextResource.config = { ...asObject(nextResource.config), ...asObject(value) };
            } else {
                nextResource[key] = value;
            }
        }
        const next = { ...resources, [resourceKey]: nextResource };
        if (asObject(patch.config).capture_enabled === true) {
            for (const { key, resource } of flowMemoryEntries(this.nodeConfig)) {
                if (key !== resourceKey && memoryNamespaceOf(resource)) {
                    next[key] = { ...resource, config: { ...asObject(resource.config), capture_enabled: false } };
                }
            }
        }
        this._emitPatch({ resources: next });
    }

    _scheduleMemoryPulseRefresh() {
        const memory = flowMemoryEntries(this.nodeConfig).find(entry => memoryNamespaceOf(entry.resource));
        if (!memory) {
            return;
        }
        const namespace = memoryNamespaceOf(memory.resource);
        if (namespace.length === 0 || namespace === this._memoryPulseLoadedFor) {
            return;
        }
        this._memoryPulseLoadedFor = namespace;
        void this._loadMemoryPulse(namespace);
    }

    async _loadMemoryPulse(namespace: string) {
        if (typeof namespace !== 'string' || namespace.length === 0) {
            throw new Error('flows-llm-node-editor: namespace required for memory pulse');
        }
        this._memoryPulse = null;
        const aggregate = await this._memoryAggregate().run({ namespace });
        if (!this.isConnected || this._memoryPulseLoadedFor !== namespace) return;
        const counts = memoryCounts(aggregate);
        this._memoryPulse = counts === null ? 'failed' : counts;
    }

    _memoryPlural(n: number, one: string, few: string, many: string) {
        const mod10 = n % 10;
        const mod100 = n % 100;
        if (mod10 === 1 && mod100 !== 11) return one;
        if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return few;
        return many;
    }

    _memoryPulseText() {
        const pulse = this._memoryPulse;
        if (pulse === 'failed') return this.t('agent_memory_resource_editor.pulse_failed');
        if (pulse === null) {
            return this.t('agent_memory_resource_editor.pulse_loading');
        }
        const parts: string[] = [];
        const facts = typeof pulse.fact === 'number' ? pulse.fact : 0;
        const observations = typeof pulse.observation === 'number' ? pulse.observation : 0;
        const models = typeof pulse.mental_model === 'number' ? pulse.mental_model : 0;
        if (facts > 0) {
            parts.push(`${facts} ${this._memoryPlural(facts, this.t('agent_memory_resource_editor.plural_fact_one'), this.t('agent_memory_resource_editor.plural_fact_few'), this.t('agent_memory_resource_editor.plural_fact_many'))}`);
        }
        if (observations > 0) {
            parts.push(`${observations} ${this._memoryPlural(observations, this.t('agent_memory_resource_editor.plural_observation_one'), this.t('agent_memory_resource_editor.plural_observation_few'), this.t('agent_memory_resource_editor.plural_observation_many'))}`);
        }
        if (models > 0) {
            parts.push(`${models} ${this._memoryPlural(models, this.t('agent_memory_resource_editor.plural_model_one'), this.t('agent_memory_resource_editor.plural_model_few'), this.t('agent_memory_resource_editor.plural_model_many'))}`);
        }
        if (parts.length > 0) {
            return parts.join(' · ');
        }
        return this.t('llm_node_editor.memory_status_pending');
    }

    _memoryResourceViewModel(memory: { key: string; resource: Record<string, unknown> }) {
        return {
            resource_id: memory.key,
            resource_type: 'agent_memory',
            name: typeof memory.resource.name === 'string' ? memory.resource.name : memory.key,
            description: '',
            tags: [],
            permission: [],
            config: asObject(memory.resource.config),
        };
    }

    _renderMemorySection() {
        const attached = flowMemoryEntries(this.nodeConfig);
        const inherited = flowMemoryEntries(this._branchDataSlice.value)
            .filter(entry => !Object.hasOwn(asObject(this.nodeConfig?.resources), entry.key));
        const selected = [...attached, ...inherited].map(entry => memoryAddress(entry.resource));
        const inheritedCapture = inherited.some(({ resource }) =>
            memoryNamespaceOf(resource) && asObject(resource.config).capture_enabled !== false);
        const canCreate = !inheritedCapture && !attached.some(({ resource }) =>
            memoryNamespaceOf(resource) && asObject(resource.config).capture_enabled !== false);
        return html`
            <section class="block memory-block" data-memory-state=${attached.length ? 'attached' : inherited.length ? 'inherited' : 'empty'}>
                ${this._sectionHeading(this.t('llm_node_editor.section_memory'), 'llm_node_editor.memory_section_help')}
                <div class="block-card content-panel memory-list">
                    ${inherited.map(entry => this._renderMemoryInheritedCard(entry))}
                    ${attached.map(entry => this._renderMemoryAttachedCard(entry, inheritedCapture))}
                    ${this._memoryPicker ? html`
                        <platform-button data-memory-catalog variant="ghost" density="compact"
                            aria-expanded="true" @click=${() => { this._memoryPicker = false; }}>
                            ${this.t('memory_catalog.close')}
                        </platform-button>
                    ` : html`
                        <div class="memory-options">
                            ${this._renderMemoryOption('catalog')}
                            ${canCreate ? this._renderMemoryOption('create') : nothing}
                        </div>
                    `}
                    ${this._memoryPicker || attached.some(entry => memoryNamespaceOf(entry.resource)) ? html`
                        <flows-memory-catalog ?hidden=${!this._memoryPicker} .selected=${selected}
                            @catalog-loaded=${(event: CustomEvent<MemoryCatalog>) => { this._memoryCatalog = event.detail; }}
                            @bank-select=${(event: CustomEvent<MemoryBankPolicy | MemoryPublication>) => this._selectBank(event.detail)}>
                        </flows-memory-catalog>` : nothing}
                </div>
            </section>
        `;
    }

    _renderMemoryOption(action: 'catalog' | 'create') {
        const catalog = action === 'catalog';
        const activate = () => {
            if (catalog) this._memoryPicker = true;
            else void this._onAttachMemory();
        };
        return html`
            <article class="memory-empty-card" role="button" tabindex="0"
                aria-busy=${!catalog && this._creatingMemory ? 'true' : nothing}
                ?data-memory-attach=${!catalog} ?data-memory-catalog=${catalog}
                aria-expanded=${catalog ? 'false' : nothing}
                @click=${activate}
                @keydown=${(event: KeyboardEvent) => {
                    if (event.key === 'Enter' || event.key === ' ') {
                        event.preventDefault();
                        activate();
                    }
                }}>
                <span class="memory-empty-title">
                    <platform-icon name=${catalog ? 'book-open' : 'brain'} size="16"></platform-icon>
                    ${this.t(catalog ? 'memory_catalog.choose' : 'llm_node_editor.memory_empty_title')}
                </span>
                <span class="memory-empty-body">
                    ${this._creatingMemory && !catalog ? this.t('memory_catalog.loading') : this.t(catalog ? 'memory_catalog.choose_hint' : 'llm_node_editor.memory_empty_body')}
                </span>
            </article>
        `;
    }

    _renderMemoryInheritedCard(entry: { key: string; resource: Record<string, unknown> }) {
        const namespace = memoryNamespaceOf(entry.resource) || String(entry.resource.name || memoryAddress(entry.resource));
        return html`
            <div class="memory-card memory-card-inherited" data-memory-inherited>
                <div class="memory-card-head">
                    <platform-icon class="memory-brain memory-brain-inherited" name="brain" size="16"></platform-icon>
                    <span class="memory-card-namespace">${namespace.length > 0 ? namespace : entry.key}</span>
                </div>
                <div class="memory-card-status">${this.t('llm_node_editor.memory_inherited', { namespace })}</div>
                <div class="block-hint">${this.t('llm_node_editor.memory_inherited_hint')}</div>
            </div>
        `;
    }

    _renderMemoryAttachedCard(memory: { key: string; resource: Record<string, unknown> }, inheritedCapture: boolean) {
        const namespace = memoryNamespaceOf(memory.resource);
        const config = asObject(memory.resource.config);
        const published = typeof config.publication_id === 'string';
        const expanded = this._memoryExpanded === memory.key;
        const detachConfirm = this._memoryDetachConfirm === memory.key;
        const locked = published || this._memoryCatalog?.banks.some(bank => bank.namespace === namespace && bank.read_only);
        const pulse = namespace && namespace === this._memoryPulseLoadedFor;
        return html`
            <div class="memory-card" data-memory-attached>
                <div class="memory-card-head">
                    <platform-icon class="memory-brain" name="brain" size="16"></platform-icon>
                    <span class="memory-card-namespace">${published ? memory.resource.name || config.publication_id : namespace}</span>
                </div>
                <div class="memory-card-status" data-memory-pulse role="status">
                    ${locked ? this.t('memory_catalog.locked') : config.capture_enabled === false ? this.t('memory_catalog.read') : this.t('memory_catalog.write')}
                    ${pulse ? html` · ${this._memoryPulseText()}` : nothing}
                    ${pulse && this._memoryPulse === 'failed' ? html`
                        <platform-button variant="secondary" density="compact" @click=${() => this._loadMemoryPulse(namespace)}>
                            ${this.t('flows_sidebar.retry')}
                        </platform-button>` : nothing}
                </div>
                <div class="memory-card-actions">
                    <platform-button
                        variant="ghost"
                        density="compact"
                        data-memory-open
                        @click=${() => { this._memoryExpanded = expanded ? '' : memory.key; }}
                    >${expanded ? this.t('llm_node_editor.memory_close') : this.t('llm_node_editor.memory_open')}</platform-button>
                    <platform-button
                        variant="ghost"
                        density="compact"
                        data-memory-detach
                        class=${detachConfirm ? 'memory-detach-confirm' : ''}
                        @click=${() => this._onDetachMemory(memory.key)}
                    >${detachConfirm ? this.t('llm_node_editor.memory_detach_confirm') : this.t('llm_node_editor.memory_detach')}</platform-button>
                </div>
                ${expanded ? html`
                    <div class="memory-full-editor" data-memory-full-editor>
                        <flows-agent-memory-resource-editor
                            compact-header
                            .bankLocked=${locked === true}
                            .inheritedCapture=${inheritedCapture}
                            .resourceId=${memory.key}
                            .resource=${this._memoryResourceViewModel(memory)}
                            @change=${(e: CustomEvent) => this._onMemoryResourceChange(e, memory.key)}
                        ></flows-agent-memory-resource-editor>
                    </div>
                ` : nothing}
            </div>
        `;
    }

    _renderContextSection() {
        const cfg = this.nodeConfig?.llm_context && typeof this.nodeConfig.llm_context === 'object'
            ? this.nodeConfig.llm_context
            : {};
        const contextResourceKey = typeof this.nodeConfig?.llm_context_resource_key === 'string'
            ? this.nodeConfig.llm_context_resource_key
            : '';
        const contextResourceOptions = this._llmContextResourceOptions();
        return html`
            <section class="block">
                ${this._sectionHeading(
                    this.t('llm_node_editor.section_context'),
                    'llm_node_editor.context_section_help',
                )}
                <div class="block-card content-panel">
                    ${contextResourceOptions.values.length > 1 || contextResourceKey.length > 0
                        ? html`
                            <platform-field
                                type="enum"
                                mode="edit"
                                .label=${this.t('llm_node_editor.context_resource')}
                                .hint=${this.t('llm_node_editor.context_resource_hint')}
                                .value=${contextResourceKey}
                                .config=${contextResourceOptions}
                                @change=${this._onLlmContextResourceChange}
                            ></platform-field>
                        `
                        : nothing}
                    <platform-llm-context-editor
                        compact
                        .config=${cfg}
                        .resolved=${this._parentContextResolved()}
                        .profiles=${this._parentContextProfiles()}
                        .budgets=${this._parentContextBudgets()}
                        .clearable=${Object.keys(cfg).length > 0}
                        @change=${this._onLlmContextChange}
                        @clear=${this._clearLlmContext}
                    ></platform-llm-context-editor>
                </div>
            </section>
        `;
    }

    _renderOutputModeSection() {
        const structured = Boolean(this.nodeConfig?.structured_output);
        return html`
            <section class="block">
                ${this._sectionHeading(
                    this.t('llm_node_editor.section_output_mode'),
                    'llm_node_editor.output_mode_help',
                )}
                <div class="block-card content-panel">
                    <platform-segmented-control
                        full-width
                        density="compact"
                        .value=${structured ? 'structured' : 'tools'}
                        .items=${[
                            { value: 'tools', label: this.t('llm_node_editor.output_mode_tools') },
                            { value: 'structured', label: this.t('llm_node_editor.output_mode_structured') },
                        ]}
                        aria-label=${this.t('llm_node_editor.output_mode_aria')}
                        @change=${(e: CustomEvent) => this._onOutputModeToggle(e.detail.value)}
                    ></platform-segmented-control>
                    <div class="block-hint">${this.t('llm_node_editor.output_mode_hint')}</div>
                </div>
            </section>
        `;
    }

    _renderOutputSchemaSection() {
        if (!this.nodeConfig?.structured_output) return '';
        const raw = this.nodeConfig?.output_schema;
        const schemaObj =
            !_isUnsetOutputSchema(raw) && typeof raw === 'object' ? raw : DEFAULT_STRUCTURED_OUTPUT_SCHEMA;
        return html`
            <section class="block">
                ${this._sectionHeading(
                    this.t('llm_node_editor.section_output_schema'),
                    'llm_node_editor.output_schema_help',
                )}
                <div class="block-card content-panel">
                    <div class="block-hint">${this.t('llm_node_editor.output_schema_strict_hint')}</div>
                    <platform-schema-editor
                        .value=${schemaObj}
                        @schema-change=${this._onOutputSchemaChange}
                    ></platform-schema-editor>
                </div>
            </section>
        `;
    }

    _exitToolEnumConfig(exitTool: unknown) {
        if (typeof exitTool !== 'string' || exitTool.length === 0) {
            throw new Error('flows-llm-node-editor: exit_tool string required');
        }
        const finishValue = 'finish';
        const byValue = new Map();
        byValue.set(finishValue, {
            value: finishValue,
            label: this.t('llm_node_editor.react_exit_tool_option_finish'),
        });
        const tools = Array.isArray(this.nodeConfig?.tools) ? this.nodeConfig.tools : [];
        for (const entry of tools) {
            const tid = this._toolEntryId(entry);
            if (tid.length === 0) {
                continue;
            }
            const callName = sanitizeToolName(tid);
            if (byValue.has(callName)) {
                continue;
            }
            const baseLabel = getToolLabel(entry);
            const label =
                baseLabel !== callName
                    ? `${baseLabel} (${callName})`
                    : baseLabel;
            byValue.set(callName, { value: callName, label });
        }
        if (!byValue.has(exitTool)) {
            byValue.set(exitTool, { value: exitTool, label: exitTool });
        }
        return { values: Array.from(byValue.values()) };
    }

    _renderReactSection() {
        if (this.nodeConfig?.structured_output) return '';
        const react = isPlainObject(this.nodeConfig?.react) ? this.nodeConfig.react : {};
        const loopMode = react.loop_mode === 'explicit' ? 'explicit' : 'auto';
        const maxIter = typeof react.max_iterations === 'number' ? react.max_iterations : 25;
        const exitTool =
            typeof react.exit_tool === 'string' && react.exit_tool.length > 0 ? react.exit_tool : 'finish';
        const strict = react.strict === undefined ? true : Boolean(react.strict);
        const reminder = typeof react.reminder_message === 'string' ? react.reminder_message : '';
        const loopModeValues = REACT_LOOP_MODES.map((m) => ({
            value: m,
            label: m === 'explicit'
                ? this.t('llm_node_editor.react_loop_explicit')
                : this.t('llm_node_editor.react_loop_auto'),
        }));
        const exitToolEnum = loopMode === 'explicit' ? this._exitToolEnumConfig(exitTool) : null;
        return html`
            <section class="block">
                ${this._sectionHeading(
                    this.t('llm_node_editor.section_react'),
                    'llm_node_editor.react_section_help',
                )}
                <div class="block-card content-panel">
                    <div class="react-composite-row">
                        <platform-field
                            class="react-field-grow"
                            mode="edit"
                            type="enum"
                            .label=${this.t('llm_node_editor.react_loop_mode')}
                            .hint=${this.t('llm_node_editor.react_loop_mode_hint')}
                            .value=${loopMode}
                            .config=${{ values: loopModeValues }}
                            @change=${this._onReactLoopMode}
                        ></platform-field>
                        <platform-field
                            class="react-field-tight"
                            mode="edit"
                            type="integer"
                            .label=${this.t('llm_node_editor.react_max_iterations')}
                            .hint=${this.t('llm_node_editor.react_max_iterations_hint')}
                            .value=${maxIter}
                            @change=${this._onReactMaxIter}
                        ></platform-field>
                    </div>
                    ${loopMode === 'explicit' ? html`
                        <div class="react-exit-strict-row">
                            <platform-field
                                class="react-field-grow"
                                mode="edit"
                                type="enum"
                                .label=${this.t('llm_node_editor.react_exit_tool')}
                                .hint=${this.t('llm_node_editor.react_exit_tool_hint')}
                                .value=${exitTool}
                                .config=${exitToolEnum}
                                @change=${this._onReactExitTool}
                            ></platform-field>
                            <platform-switch
                                size="sm"
                                ?checked=${strict}
                                .label=${this.t('llm_node_editor.react_strict')}
                                @change=${this._onReactStrict}
                            ></platform-switch>
                        </div>
                        <platform-field
                            mode="edit"
                            type="string"
                            .label=${this.t('llm_node_editor.react_reminder')}
                            .hint=${this.t('llm_node_editor.react_reminder_hint')}
                            .value=${reminder}
                            @change=${this._onReactReminder}
                        ></platform-field>
                    ` : ''}
                </div>
            </section>
        `;
    }

    _renderToolsSection() {
        if (this.nodeConfig?.structured_output) return '';
        const tools = Array.isArray(this.nodeConfig?.tools) ? this.nodeConfig.tools : [];
        return html`
            <section class="block">
                ${this._sectionHeading(
                    this.t('llm_node_editor.section_tools'),
                    'llm_node_editor.tools_section_help',
                    '/documentation/scenarios/flows/configure-agent-answers/',
                )}
                <div class="block-card content-panel">
                    <div class="row">
                        ${tools.map((t) => {
                            const vm = this._toolChipVisualMeta(t);
                            const tid = this._toolEntryId(t);
                            const isLocal = isLocalToolRef(t);
                            const language = toolRefLanguage(t);
                            const hasLanguageIcon = language.length > 0 && !isLocal;
                            const chipIcon = isLocal
                                ? html`<platform-icon name="monitor" size="14"></platform-icon>`
                                : hasLanguageIcon
                                    ? html`<platform-icon colored name=${flowCodeLanguageIconName(language)} size="16" aria-hidden="true"></platform-icon>`
                                    : html`<platform-icon name=${vm.icon} size="14"></platform-icon>`;
                            return html`
                            <span class=${isLocal ? 'chip chip-local' : 'chip'}
                                title=${isLocal ? this.t('llm_node_editor.local_tool_hint') : nothing}
                                @click=${() => this._onEditTool(t)}>
                                ${chipIcon}
                                <span class="chip-label">${getToolLabel(t)}</span>
                                ${isLocal ? html`<span class="chip-device-badge">${this.t('llm_node_editor.local_tool_badge')}</span>` : nothing}
                                ${isPlainObject(t) && t.node_type === 'flow' ? html`
                                    <platform-button
                                        variant="secondary"
                                        density="dense"
                                        class="chip-call-type"
                                        data-call-type=${t.call_type === 'handoff' ? 'handoff' : 'call'}
                                        aria-label=${this.t('llm_node_editor.flow_tool_call_type_aria', {
                                            name: getToolLabel(t),
                                        })}
                                        title=${this.t('llm_node_editor.flow_tool_call_type_hint')}
                                        @click=${(e: Event) => {
                                            e.stopPropagation();
                                            this._onToggleFlowToolCallType(tid);
                                        }}
                                    >${t.call_type === 'handoff'
                                        ? this.t('llm_node_editor.call_type_handoff_short')
                                        : this.t('llm_node_editor.call_type_call_short')}</platform-button>
                                ` : nothing}
                                <platform-button
                                    variant="ghost"
                                    icon-only
                                    density="dense"
                                    class="chip-remove"
                                    aria-label=${this.t('llm_node_editor.tools_remove')}
                                    @click=${(e: Event) => { e.stopPropagation(); this._onRemoveTool(tid); }}
                                >
                                    <platform-icon name="x" size="12"></platform-icon>
                                </platform-button>
                            </span>
                        `;
                        })}
                    </div>
                    <div class="add-tools">
                        <platform-button variant="secondary" density="compact" @click=${this._onPickTool}>
                            <platform-icon name="plus"></platform-icon>
                            ${this.t('llm_node_editor.tools_add_library')}
                        </platform-button>
                    </div>
                </div>
            </section>
        `;
    }

    _renderFocusSettings() {
        const section = typeof this.focusSection === 'string' && this.focusSection.length > 0
            ? this.focusSection
            : 'prompt';
        if (section === 'prompt') {
            return html`
                <div slot="settings" class="stack focus-stage focus-prompt">
                    ${this._renderNameField()}
                    ${this._renderPromptSection()}
                </div>
            `;
        }
        if (section === 'model') {
            return html`
                <div slot="settings" class="stack focus-stage">
                    ${this._renderLlmSection()}
                    ${this._renderContextSection()}
                </div>
            `;
        }
        if (section === 'memory') {
            return html`
                <div slot="settings" class="stack focus-stage">
                    ${this._renderMemorySection()}
                </div>
            `;
        }
        if (section === 'skills_tools') {
            return html`
                <div slot="settings" class="stack focus-stage">
                    ${this._renderOutputModeSection()}
                    ${this._renderReactSection()}
                    ${this._renderAgentSkillsSection()}
                    ${this._renderToolsSection()}
                    ${this._renderOutputSchemaSection()}
                </div>
            `;
        }
        if (section === 'advanced') {
            return html`
                <div slot="settings" class="stack focus-stage">
                    ${this._renderMessagesFilterSection()}
                </div>
            `;
        }
        throw new Error(`flows-llm-node-editor: unknown focusSection "${section}"`);
    }

    override render(): TemplateResult {
        return html`
            <flows-base-node-editor
                .nodeId=${this.nodeId}
                .flowId=${this.flowId}
                .branchId=${this.branchId}
                .nodeConfig=${this.nodeConfig}
                .flowNodeType=${this.flowNodeType.length > 0 ? this.flowNodeType : 'llm_node'}
                .flowVariables=${this.flowVariables}
                .graphNodes=${this.graphNodes}
                .previewExecutionState=${this.previewExecutionState}
                .dataflowNode=${this.dataflowNode}
                ?embedded=${this.embedded}
                ?focusMode=${this.focusMode === true}
                .focusSection=${typeof this.focusSection === 'string' ? this.focusSection : 'prompt'}
            >
                ${this.focusMode === true
                    ? this._renderFocusSettings()
                    : html`
                        <div slot="settings" class="stack">
                            ${this._renderPromptSection()}
                            ${this._renderLlmSection()}
                            ${this._renderContextSection()}
                            ${this._renderMemorySection()}
                            ${this._renderMessagesFilterSection()}
                            ${this._renderOutputModeSection()}
                            ${this._renderReactSection()}
                            ${this._renderAgentSkillsSection()}
                            ${this._renderToolsSection()}
                            ${this._renderOutputSchemaSection()}
                        </div>
                    `}
            </flows-base-node-editor>
        `;
    }
}

customElements.define('flows-llm-node-editor', FlowsLlmNodeEditor);
