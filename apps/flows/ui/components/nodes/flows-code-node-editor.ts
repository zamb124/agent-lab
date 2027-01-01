/**
 * flows-code-node-editor — редактор code-ноды.
 *
 * Поля: `code`, `parameters_schema`, `language` (NodeConfig / CodeNode).
 * Область кода — `flows-code-workbench` (общий UI с code-ресурсом).
 */

import { draftFeedback } from '../editor/draft-feedback.js';
import type { ExecutionIssues } from '../../_helpers/node-test-run-registry.js';
import '@platform/lib/components/fields/platform-field.js';
import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import './flows-base-node-editor.js';
import '../common/flows-tool-list.js';
import { programPickerOptions, toolEditorOptions } from '../../_helpers/flows-tool-ref.js';
import '../editors/flows-code-workbench.js';
import { asString, executionBranchId, isPlainObject } from '../../_helpers/flows-resolvers.js';
import {
    normalizeFlowCodeLanguage,
} from '../../_helpers/flows-code-languages.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';

const EMPTY_PARAMETERS_SCHEMA: Record<string, unknown> = Object.freeze({
    type: 'object',
    properties: {},
    required: [],
});

export class FlowsCodeNodeEditor extends PlatformElement {
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        _issues: { state: true },
        nodeId: { type: String },
        toolOwner: { attribute: false },
        flowId: { type: String },
        branchId: { type: String },
        nodeConfig: { type: Object },
        flowNodeType: { type: String },
        flowVariables: { type: Object },
        graphNodes: { type: Array },
        previewExecutionState: { type: Object },
        dataflowNode: { type: Object },
        embedded: { type: Boolean, reflect: true },
    }
    declare _issues: ExecutionIssues | undefined;
    declare nodeId: string;
    declare toolOwner: string | null;
    declare flowId: string;
    declare branchId: string;
    declare nodeConfig: Record<string, unknown> | null;
    declare flowNodeType: string;
    declare flowVariables: Record<string, unknown> | null;
    declare graphNodes: unknown[] | null;
    declare previewExecutionState: Record<string, unknown> | null;
    declare dataflowNode: Record<string, unknown> | null;
    declare embedded: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                height: 100%;
                min-height: 0;
            }
            .tool-defaults {
                display: grid;
                gap: var(--space-3);
                padding: var(--space-3);
                margin-top: var(--space-3);
                border-radius: var(--radius-md);
                background: var(--glass-tint-medium);
                overflow-wrap: anywhere;
            }
            .tool-defaults summary { cursor: pointer; font-weight: var(--font-semibold); }
            .tool-defaults[open] .tool-desc { margin-block: var(--space-2); }
            .tool-defaults platform-field { min-width: 0; }
            .tool-section-title, .tool-desc { margin: 0; }
            .tool-desc { color: var(--text-secondary); font-size: var(--text-sm); }
            .settings-wrap {
                display: flex;
                flex-direction: column;
                gap: 0;
            }
        `,
    ];
    private _completionVariableKeys: string[];
    private _completionVariableKeysFingerprint: string;
    private _parametersSchemaCache: Record<string, unknown>;
    private _parametersSchemaFingerprint: string;

    constructor() {
        super();
        this.nodeId = '';
        this.toolOwner = null;
        this.flowId = '';
        this.branchId = '';
        this.nodeConfig = null;
        this.flowNodeType = 'code';
        this.flowVariables = null;
        this.graphNodes = null;
        this.previewExecutionState = null;
        this.dataflowNode = null;
        this.embedded = false;
        this._completionVariableKeys = [];
        this._completionVariableKeysFingerprint = '';
        this._parametersSchemaCache = EMPTY_PARAMETERS_SCHEMA;
        this._parametersSchemaFingerprint = '';
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate?.(changed);
        if (changed.has('nodeId') || changed.has('flowId') || changed.has('branchId')) this._issues = undefined;
        if (changed.has('flowVariables')) {
            this._syncCompletionVariableKeys();
        }
        if (changed.has('nodeConfig')) {
            this._syncParametersSchema();
        }
    }

    _syncCompletionVariableKeys() {
        const fv = isPlainObject(this.flowVariables) ? this.flowVariables : {};
        const keys = Object.keys(fv);
        const fingerprint = JSON.stringify(keys);
        if (fingerprint === this._completionVariableKeysFingerprint) {
            return;
        }
        this._completionVariableKeys = keys;
        this._completionVariableKeysFingerprint = fingerprint;
    }

    _syncParametersSchema() {
        const cfg = isPlainObject(this.nodeConfig) ? this.nodeConfig : {};
        const schema = cfg.parameters_schema;
        if (isPlainObject(schema)) {
            const fingerprint = JSON.stringify(schema);
            if (fingerprint === this._parametersSchemaFingerprint) {
                return;
            }
            this._parametersSchemaCache = schema;
            this._parametersSchemaFingerprint = fingerprint;
            return;
        }
        this._parametersSchemaCache = EMPTY_PARAMETERS_SCHEMA;
        this._parametersSchemaFingerprint = '';
    }

    _emitPatch(patch: Record<string, unknown>) {
        this.emit('change', { nodeId: this.nodeId, patch });
    }

    _onWorkbenchChange(e: CustomEvent) {
        const d = e.detail;
        if (!d || typeof d !== 'object' || !('type' in d)) {
            throw new Error('flows-code-node-editor: code-workbench-change detail');
        }
        if (d.type === 'entrypoint') {
            this._emitPatch({ entrypoint: d.value });
            return;
        }
        if (d.type === 'code') {
            const patch: Record<string, unknown> = { code: asString(d.value) };
            if (this.toolOwner === null) patch.tool_id = null;
            if (isPlainObject(d.parameters_schema)) {
                patch.parameters_schema = d.parameters_schema;
            }
            this._emitPatch(patch);
            return;
        }
        if (d.type === 'parameters_schema') {
            this._emitPatch({ parameters_schema: d.parameters_schema });
            return;
        }
        if (d.type === 'language') {
            if (typeof d.language !== 'string' || d.language.length === 0) {
                throw new Error('flows-code-node-editor: language required');
            }
            const patch: Record<string, unknown> = { language: normalizeFlowCodeLanguage(d.language) };
            if (typeof d.code === 'string') {
                patch.code = d.code;
                patch.entrypoint = null;
                if (this.toolOwner === null) patch.tool_id = null;
            }
            if (isPlainObject(d.parameters_schema)) {
                patch.parameters_schema = d.parameters_schema;
            }
            this._emitPatch(patch);
            return;
        }
        throw new Error('flows-code-node-editor: unknown code-workbench-change type');
    }

    _changeSetting(key: string, event: CustomEvent, group?: string) {
        event.stopPropagation();
        const current = this.nodeConfig?.params;
        const params: Record<string, unknown> = isPlainObject(current) ? { ...current } : {};
        const value = asString(event.detail?.value).trim();
        const original = group ? params[group] : params;
        const values: Record<string, unknown> = isPlainObject(original) ? { ...original } : {};
        if (value) values[key] = value;
        else delete values[key];
        if (!group) {
            this._emitPatch({ params: values });
            return;
        }
        if (Object.keys(values).length) params[group] = values;
        else delete params[group];
        this._emitPatch({ params });
    }

    _renderDefaults(schema: Record<string, unknown>) {
        if (!this.embedded || !isPlainObject(schema.properties)) return nothing;
        const current = this.nodeConfig?.params;
        const params = isPlainObject(current) ? current : {};
        const renderField = (key: string, setting: string, group?: string) => {
            const profile = group ? params[group] : params;
            const prompt = setting.endsWith('_prompt');
            return html`
                <platform-field
                    type=${prompt ? 'text' : 'string'}
                    mode="edit"
                    .label=${this.t(`tool_settings.settings.${setting}`)}
                    .placeholder=${prompt
                        ? this.t('tool_settings.prompt_placeholder')
                        : this.t('tool_settings.model_placeholder')}
                    .value=${isPlainObject(profile) ? asString(profile[key]) : ''}
                    @change=${(event: CustomEvent) => this._changeSetting(key, event, group)}
                ></platform-field>
            `;
        };
        const controls = Object.entries(schema.properties).flatMap(([key, field]) => {
            if (!isPlainObject(field)) return [];
            const setting = field['x-tool-setting'];
            if (typeof setting === 'string' && setting) return [renderField(key, setting)];
            if (!isPlainObject(setting) || !isPlainObject(setting.fields)) return [];
            return Object.entries(setting.fields).flatMap(([name, label]) =>
                typeof label === 'string' && label ? [renderField(name, label, key)] : []
            );
        });
        if (!controls.length) return nothing;
        return html`
            <section class="tool-defaults">
                <h4 class="tool-section-title">${this.t('tool_settings.defaults')}</h4>
                <p class="tool-desc">${this.t('tool_settings.defaults_hint')}</p>
                ${controls}
            </section>
        `;
    }

    private _renderProgramTools() {
        if (this.flowNodeType !== 'code') return nothing;
        const read = () => Array.isArray(this.nodeConfig?.tools) ? this.nodeConfig.tools : [];
        const commit = (tools: unknown[]) => this._emitPatch({ tools });
        return html`
            <details class="tool-defaults program-tools">
                <summary>${this.t('tool_settings.dependencies', { n: read().length })}</summary>
                <p class="tool-desc">${this.t('tool_settings.dependencies_hint')}</p>
                <flows-tool-list
                    .tools=${read()}
                    .onEdit=${(ref?: unknown) => this.openModal('flows.embedded_tool_config', {
                        ...toolEditorOptions(read, ref, commit),
                        hostNodeId: JSON.stringify([this.toolOwner, this.nodeId]),
                        flowId: this.flowId, branchId: this.branchId,
                    })}
                    .onPick=${() => this.openModal('flows.tool_picker', programPickerOptions(read, commit, 'dependency'))}
                    .onUpdate=${commit}
                ></flows-tool-list>
            </details>
        `;
    }

    override render(): TemplateResult {
        const cfg = isPlainObject(this.nodeConfig) ? this.nodeConfig : {};
        const code = typeof cfg.code === 'string' ? cfg.code : '';
        const language = normalizeFlowCodeLanguage(cfg.language);
        const bid = executionBranchId(this.branchId);
        const fid = typeof this.flowId === 'string' ? this.flowId : '';
        return html`
            <flows-base-node-editor
                .nodeId=${this.nodeId}
                .flowId=${this.flowId}
                .branchId=${this.branchId}
                .nodeConfig=${this.nodeConfig}
                .flowNodeType=${this.flowNodeType.length > 0 ? this.flowNodeType : 'code'}
                .flowVariables=${this.flowVariables}
                .graphNodes=${this.graphNodes}
                .previewExecutionState=${this.previewExecutionState}
                .dataflowNode=${this.dataflowNode}
                ?embedded=${this.embedded}
                .toolMode=${this.toolOwner !== null}
                @change=${(e: CustomEvent) => {
                    const detail = e.detail;
                    if (!detail || typeof detail !== 'object' || !('patch' in detail)) {
                        return;
                    }
                    e.stopPropagation();
                    this.emit('change', detail);
                }}
                @execution-issues=${(event: CustomEvent<ExecutionIssues>) => {
                    event.stopPropagation();
                    this._issues = event.detail;
                }}
                @delete-node=${(e: CustomEvent) => this.emit('delete-node', e.detail)}
                @duplicate-node=${(e: CustomEvent) => this.emit('duplicate-node', e.detail)}
            >
                <div slot="settings" class="settings-wrap">
                    <flows-code-workbench
                        variant=${this.toolOwner === null ? 'node' : 'tool'}
                        .scopeKey=${JSON.stringify(this.toolOwner === null
                            ? [fid, bid, this.nodeId]
                            : [fid, bid, this.toolOwner, this.nodeId])}
                        .issues=${this._issues}
                        .code=${code}
                        .reviewTarget=${cfg}
                        .changedLines=${draftFeedback.get(cfg)?.lines}
                        .language=${language}
                        .entrypoint=${asString(cfg.entrypoint)}
                        .parametersSchema=${this._parametersSchemaCache}
                        .starterProfile=${this.flowNodeType === 'map' ? 'map' : 'default'}
                        .completionFlowId=${fid}
                        .completionBranchId=${bid}
                        .completionVariableKeys=${this._completionVariableKeys}
                        @code-workbench-change=${this._onWorkbenchChange}
                    ></flows-code-workbench>
                    ${this._renderDefaults(isPlainObject(cfg.parameters_schema) ? cfg.parameters_schema : {})}
                    ${this._renderProgramTools()}
                </div>
            </flows-base-node-editor>
        `;
    }
}

customElements.define('flows-code-node-editor', FlowsCodeNodeEditor);
