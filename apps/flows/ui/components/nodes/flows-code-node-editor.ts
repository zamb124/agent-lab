/**
 * flows-code-node-editor — редактор code-ноды.
 *
 * Поля: `code`, `parameters_schema`, `language` (NodeConfig / CodeNode).
 * Область кода — `flows-code-workbench` (общий UI с code-ресурсом).
 */

import { draftFeedback } from '../editor/draft-feedback.js';
import type { ExecutionIssues } from '../../_helpers/node-test-run-registry.js';
import { html, css } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import './flows-base-node-editor.js';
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
            const patch: Record<string, unknown> = { code: asString(d.value), tool_id: null };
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
                patch.tool_id = null;
            }
            if (isPlainObject(d.parameters_schema)) {
                patch.parameters_schema = d.parameters_schema;
            }
            this._emitPatch(patch);
            return;
        }
        throw new Error('flows-code-node-editor: unknown code-workbench-change type');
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
                        variant="node"
                        .scopeKey=${JSON.stringify([fid, bid, this.nodeId])}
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
                </div>
            </flows-base-node-editor>
        `;
    }
}

customElements.define('flows-code-node-editor', FlowsCodeNodeEditor);
