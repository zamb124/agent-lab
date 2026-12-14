/**
 * FlowEditorPage — визуальный редактор flow.
 *
 * Макет:
 *   breadcrumbs + единая chrome-bar (``flows-editor-header`` + слот Interface-инструментов)
 *   .editor-shell: канва / Interface editor (tabs+canvas) / Run
 * Глобальные Publish и статус — только в шапке, на все ракурсы.
 */

import { toolbarShellStyles } from '@platform/lib/styles/shared/toolbar-shell.styles.js';
import { workspacePaletteStyles } from '@platform/lib/styles/shared/panel-shell.styles.js';
import { clearGraphDraft, readGraphDraft, writeGraphDraft } from '../_helpers/flow-graph-draft.js';
import { inlineAlert, inlineNotice } from '@platform/lib/styles/shared/records.styles.js';
import type { OpController, SliceController, ControllerFor } from '@platform/lib/base/use-resource.js';
import { html, css, nothing } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import { CoreEvents } from '@platform/lib/events/index.js';
import '@platform/lib/components/platform-breadcrumbs.js';
import '../components/editor/flows-editor-header.js';
import '../components/editor/flows-node-types-sidebar.js';
import '../components/editor/flows-flow-property-panel.js';
import '../components/editor/flows-property-panel.js';
import '../components/editor/flows-resource-property-panel.js';
import '../components/editor/flows-bottom-toolbar.js';
import '../components/editor/flows-execution-panel.js';
import '../components/editor/flows-floating-panel.js';
import '../components/editor/flows-node-ai-helper.js';
import { FlowsFlowCanvas } from '../components/flow-canvas/flows-flow-canvas.js';
import '../modals/flows-edge-condition-modal.js';
import '../modals/flows-incoming-policy-modal.js';
import '../modals/flows-variable-mapping-modal.js';
import '../modals/flows-library-picker-modal.js';
import '../modals/flows-tool-create-modal.js';
import '../modals/flows-agent-skill-picker-modal.js';
import '../modals/flows-embedded-tool-config-modal.js';
import '../modals/flows-code-node-drop-modal.js';
import '../modals/flows-code-modal.js';
import '../modals/flows-code-docs-modal.js';
import '../modals/flows-code-examples-modal.js';
import '../modals/flows-canvas-help-modal.js';
import '../modals/flows-api-console-modal.js';
import '../modals/flows-raw-json-modal.js';
import '../modals/flows-state-modal.js';
import '../modals/flows-node-run-result-modal.js';
import { getNodeTypeMeta, getCategoryToken } from '../_helpers/node-icons.js';
import { asArray, isPlainObject } from '../_helpers/flows-resolvers.js';
import {
    EDITOR_LAYOUT_AGENT,
    isAgentFocusEligible,
    writeEditorLayoutPreference,
} from '../_helpers/flow-editor-layout.js';
import '../components/editor/flows-agent-focus-studio.js';
import { FlowsInterfaceEditor } from '../components/interface-editor/flows-interface-editor.js';
import '../components/interface-editor/flows-interface-toolbar.js';
import { acknowledgeDraft, interfaceDocumentKey, stableStringify } from '../components/interface-editor/interface-editor-drafts.js';
import { hasBlockingProblems } from '../_helpers/interface-editor-domain.js';
import type { InterfaceEditorUiSlice } from '../events/editor.types.js';
import '../modals/flows-interface-template-modal.js';
import '../modals/flows-interface-html-editor-modal.js';
import { saveEditorFlow } from '../_helpers/flow-editor-save.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';

function isInterfaceUi(value: unknown): value is InterfaceEditorUiSlice {
    return isPlainObject(value);
}

function editorState(value: unknown): Record<string, unknown> {
    if (!isPlainObject(value)) throw new Error('flow-editor-page: editor state required');
    return value;
}

function requireInterfaceUi(value: unknown): InterfaceEditorUiSlice {
    if (!isInterfaceUi(value)) {
        throw new Error('flow-editor-page: interface ui required');
    }
    return value;
}

function interfaceHistory(ui: InterfaceEditorUiSlice): Record<string, unknown> | null {
    if (ui.history === null || ui.history === undefined) {
        return null;
    }
    if (!isPlainObject(ui.history)) {
        throw new Error('flow-editor-page: interface history must be an object');
    }
    return ui.history;
}

function historyCount(history: Record<string, unknown> | null, field: 'past' | 'future'): number {
    if (history === null) {
        return 0;
    }
    const stack = history[field];
    if (!Array.isArray(stack)) {
        throw new Error(`flow-editor-page: interface history.${field} required`);
    }
    return stack.length;
}

function editorDetail(event: Event, label: string): Record<string, unknown> {
    if (!(event instanceof CustomEvent) || !isPlainObject(event.detail)) {
        throw new Error(`flow-editor-page: ${label} detail required`);
    }
    return event.detail;
}

export class FlowEditorPage extends PlatformPage {
    static override properties: PropertyDeclarations = {
        blank: { type: Boolean },
        _canvasName: { state: true },
        flowId: { type: String, attribute: 'flow-id' },
        branchId: { type: String, attribute: 'branch-id' },
        _flowSettingsOpen: { state: true, type: Boolean },
        _paletteOpen: { state: true, type: Boolean },
        _nodeAiHelperOpen: { state: true, type: Boolean },
        _publishFailure: { state: true },
        _draftNotice: { state: true },
    }
    declare blank: boolean;
    declare _canvasName: string;
    declare flowId: string;
    declare branchId: string;
    declare _flowSettingsOpen: boolean;
    declare _paletteOpen: boolean;
    declare _nodeAiHelperOpen: boolean;
    declare _publishFailure: string | null;

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        toolbarShellStyles,
        workspacePaletteStyles,
        css`
            .publish-error { ${inlineAlert} }
            .draft-notice { ${inlineNotice} }
            :host {
                flex: 1; min-width: 0; min-height: 0;
                display: flex; flex-direction: column;
                background: var(--bg-elevated); overflow: hidden;
            }
            .editor-chrome {
                flex-shrink: 0;
                background: var(--glass-solid-medium);
                border-bottom: 1px solid var(--border-subtle);
                box-shadow: var(--glass-shadow-subtle);
            }
            .editor-breadcrumbs {
                padding: var(--space-2) var(--space-4) 0;
            }
            .editor-shell {
                flex: 1; min-height: 0;
                display: flex; position: relative;
            }
            .canvas-host {
                flex: 1;
                min-width: 0;
                position: relative;
                display: flex;
                flex-direction: column;
                /* Содержит z-index детей (тулбар 6, execution 5, property panel 20): иначе они бьются с rail (5)
                   на уровне .editor-shell и перекрывают модалку/развёрнутую панель справа. */
                isolation: isolate;
                z-index: 0;
            }
            .canvas-host > flows-floating-panel {
                z-index: 20;
            }
            .editor-right-rail {
                position: absolute;
                top: var(--space-3);
                right: var(--space-3);
                bottom: var(--space-3);
                width: min(26.25rem, calc(100% - 2 * var(--space-3)));
                z-index: 5;
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                pointer-events: none;
            }
            :host(.flow-settings-panel-open) .editor-right-rail {
                z-index: 92;
            }
            .editor-right-rail > * {
                pointer-events: auto;
            }
            .layout-toggle-float {
                position: absolute;
                top: var(--space-3);
                right: var(--space-3);
                z-index: 8;
                transition: transform 120ms ease;
            }
            .layout-toggle-float:active {
                transform: scale(0.94);
            }
            .agent-studio-host {
                flex: 1;
                min-width: 0;
                min-height: 0;
                display: flex;
                flex-direction: column;
                position: relative;
                isolation: isolate;
                z-index: 0;
            }
            .flow-settings-dismiss-layer {
                position: fixed;
                inset: 0;
                z-index: 90;
                background: transparent;
                cursor: default;
            }
            .flow-settings-dismiss-safe {
                position: relative;
                z-index: 91;
            }
            .interface-host { flex: 1; min-width: 0; min-height: 0; }
            .editor-chrome-bar {
                min-width: 0;
            }
        `,
    ];
    private _editor: ControllerFor<'flows/editor'>;
    private readonly _auth = this.select(state => state.auth);
    private _flowUpdate: ControllerFor<'flows/flow_update'>;
    private _flows: ControllerFor<'flows/flows'>;
    private _editorStateOp: OpController;
    private _dataflowInspectOp: OpController;
    private _interfaceUi: ControllerFor<'flows/interface_editor'>;
    private _assistOp: OpController;
    private _dataflowTimer: ReturnType<typeof setTimeout> | null;
    private _lastDataflowKey: string;
    private _pendingDataflowKey: string;
    private _dataflowSeq: number;
    private _previewGeneration = 0;
    private _graphScope: string | null = null;
    private _lastGraph: Record<string, unknown> | null = null;
    declare _draftNotice: 'restored' | 'secret' | 'conflict' | 'unavailable' | null;

    constructor() {
        super();
        this._publishFailure = null;
        this._draftNotice = null;
        this.blank = false;
        this._canvasName = '';
        this.flowId = '';
        this.branchId = 'base';
        this._paletteOpen = false;
        this._flowSettingsOpen = false;
        this._nodeAiHelperOpen = false;
        this._editor = this.useOp('flows/editor');
        this._flowUpdate = this.useOp('flows/flow_update');
        this._flows = this.useResource('flows/flows');
        this._editorStateOp = this.useOp('flows/code_editor_state');
        this._dataflowInspectOp = this.useOp('flows/dataflow_inspect');
        this._interfaceUi = this.useSlice('flows/interface_editor');
        this._assistOp = this.useOp('flows/flow_ui_assist');
        this._dataflowTimer = null;
        this._lastDataflowKey = '';
        this._pendingDataflowKey = '';
        this._dataflowSeq = 0;
        this.useEvent(CoreEvents.ROUTER_ROUTE_CHANGED, () => this._loadFlowIfNeeded());
        this.useEvent('flows/flows/item_loaded', (e) => {
            const payload = isPlainObject(e.payload) ? e.payload : null;
            const item = payload !== null && isPlainObject(payload.item) ? payload.item : null;
            if (!this.blank && item && item.flow_id === this.flowId) {
                this._applyFlow(item);
            }
        });
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.useDomEvent(window, 'pagehide', this._cacheGraph);
        this.classList.toggle('flow-settings-panel-open', Boolean(this._flowSettingsOpen));
        this._loadFlowIfNeeded();
    }

    override disconnectedCallback(): void {
        this._cacheGraph();
        if (this._dataflowTimer) {
            clearTimeout(this._dataflowTimer);
            this._dataflowTimer = null;
        }
        super.disconnectedCallback();
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        this._cacheGraph();
        if (changed.has('flowId')) {
            this._paletteOpen = false;
            this._flowSettingsOpen = false;
        }
        if (changed.has('_flowSettingsOpen') || changed.has('flowId')) {
            this.classList.toggle('flow-settings-panel-open', Boolean(this._flowSettingsOpen));
        }
        if (changed.has('flowId') || changed.has('branchId')) {
            this._publishFailure = null;
            this._loadFlowIfNeeded();
        }
    }

    private _graphKey() {
        const key = interfaceDocumentKey(this._auth.value, this.flowId, this.branchId);
        return this.blank ? 'canvas/' + key : key;
    }

    private readonly _cacheGraph = () => {
        const state = this._editor.state;
        if (!this._graphScope || state.flowId !== this.flowId || state.currentBranchId !== this.branchId
            || !state.isDirty || !state.branchData || state.branchData === this._lastGraph
            || !this._auth.value.activeCompanyId || !this._auth.value.user || this._graphScope !== this._graphKey()) return;
        const version = this.blank ? 'canvas' : state.flowConfig?.version;
        if (typeof version !== 'string' || !version) return;
        try {
            writeGraphDraft(this._graphScope, version, state.branchData, this._canvasName);
            this._lastGraph = state.branchData;
            this._draftNotice = null;
        } catch (error) {
            if (!(error instanceof DOMException)) throw error;
            this._draftNotice = 'unavailable';
        }
    };

    private _restoreGraph() {
        const state = this._editor.state;
        const version = this.blank ? 'canvas' : state.flowConfig?.version;
        if (typeof version !== 'string' || !version || !state.branchData || !this._auth.value.activeCompanyId || !this._auth.value.user) return;
        const key = this._graphKey();
        if (this._graphScope === key) return;
        this._graphScope = key;
        this._lastGraph = state.branchData;
        this._draftNotice = null;
        try {
            const saved = readGraphDraft(key, version, state.branchData);
            if (saved.status === 'missing') return;
            if (saved.status === 'conflict') {
                this._draftNotice = 'conflict';
                return;
            }
            if (this.blank) this._canvasName = saved.name;
            this._editor.updateBranchData({ data: saved.data });
            this._lastGraph = this._editor.state.branchData;
            this._draftNotice = saved.excludedSecrets ? 'secret' : 'restored';
        } catch (error) {
            if (!(error instanceof Error)) throw error;
            this._draftNotice = 'unavailable';
        }
    }

    _onDismissFlowSettingsBackdrop() {
        this._flowSettingsOpen = false;
    }

    _loadFlowIfNeeded() {
        if (!this.flowId) return;
        const editorState = this._editor.state;
        if (editorState.flowId === this.flowId && editorState.currentBranchId === this.branchId) {
            if (editorState.isDirty) {
                if (!this._graphScope && this._auth.value.activeCompanyId && this._auth.value.user) {
                    this._graphScope = this._graphKey();
                    this._cacheGraph();
                }
            } else {
                this._restoreGraph();
            }
            return;
        }
        if (this.blank) {
            this._canvasName = this.t('flow_create_modal.blank_default');
            this._editor.setFlow({
                flow: { flow_id: this.flowId, name: this._canvasName, nodes: {}, edges: [], entry: null,
                    variables: {}, resources: {}, triggers: {}, branches: {} },
                branchId: 'base', previewExecutionState: null,
            });
            this._restoreGraph();
            return;
        }
        const cached = this._flows.byId && this._flows.byId[this.flowId];
        if (cached) {
            this._applyFlow(cached);
            return;
        }
        this._flows.get(this.flowId);
    }

    async _applyFlow(flow: unknown) {
        const flowId = this.flowId;
        const branchId = this.branchId;
        const generation = ++this._previewGeneration;
        this._editor.setFlow({
            flow,
            branchId: this.branchId,
            previewExecutionState: null,
        });
        this._restoreGraph();
        const apiBranch = (typeof this.branchId !== 'string' || this.branchId.length === 0 || this.branchId === 'base') ? 'default' : this.branchId;
        const previewExecutionState = await this._editorStateOp.run({
            flow_id: this.flowId,
            branch_id: apiBranch,
        });
        if (!this.isConnected || generation !== this._previewGeneration || flowId !== this.flowId || branchId !== this.branchId) return;
        if (previewExecutionState !== null) {
            (this._editor.setPreviewExecutionState({ snapshot: previewExecutionState }));
        }
        this._scheduleDataflowRefresh(editorState(this._editor.state));
    }

    _buildDataflowPayload(state: Record<string, unknown>) {
        const branchData = isPlainObject(state.branchData) ? state.branchData : null;
        if (!branchData || !isPlainObject(branchData.nodes)) return null;
        const apiBranch = (typeof this.branchId !== 'string' || this.branchId.length === 0 || this.branchId === 'base')
            ? 'default'
            : this.branchId;
        const interfaceConfig = this._resolvedInterfaceConfig(state);
        return {
            flow_id: this.flowId.length > 0
                ? this.flowId
                : (typeof state.flowId === 'string' && state.flowId.length > 0 ? state.flowId : null),
            branch_id: apiBranch,
            entry: typeof branchData.entry === 'string' && branchData.entry.length > 0 ? branchData.entry : null,
            nodes: branchData.nodes,
            edges: Array.isArray(branchData.edges) ? branchData.edges : [],
            variables: isPlainObject(branchData.variables) ? branchData.variables : {},
            triggers: isPlainObject(state.flowConfig) && isPlainObject(state.flowConfig.triggers) ? state.flowConfig.triggers : {},
            interface: isPlainObject(interfaceConfig) ? interfaceConfig : null,
            sample_state: isPlainObject(state.previewExecutionState) ? state.previewExecutionState : null,
            observed_runs: isPlainObject(state.dataflowObservations) ? state.dataflowObservations : {},
        };
    }

    _scheduleDataflowRefresh(state: Record<string, unknown>) {
        if (this.blank) return;
        const payload = this._buildDataflowPayload(state);
        if (!payload) {
            if (state.dataflow) (this._editor.setDataflow({ dataflow: null }));
            return;
        }
        const key = stableStringify(payload);
        if (key === this._lastDataflowKey || key === this._pendingDataflowKey) return;
        this._pendingDataflowKey = key;
        if (this._dataflowTimer) clearTimeout(this._dataflowTimer);
        this._dataflowTimer = setTimeout(() => {
            this._dataflowTimer = null;
            void this._refreshDataflow(key, payload);
        }, 220);
    }

    async _refreshDataflow(key: string, payload: Record<string, unknown>) {
        const seq = ++this._dataflowSeq;
        const dataflow = await this._dataflowInspectOp.run(payload);
        if (seq !== this._dataflowSeq || key !== this._pendingDataflowKey) return;
        if (this._dataflowInspectOp.error !== null) {
            this._pendingDataflowKey = '';
            throw new Error(`flow editor: dataflow inspect failed: ${this._dataflowInspectOp.error}`);
        }
        this._lastDataflowKey = key;
        this._pendingDataflowKey = '';
        (this._editor.setDataflow({ dataflow }));
    }

    _panelHeaderForNode(nodeId: string, state: Record<string, unknown>) {
        const branchData = isPlainObject(state.branchData) ? state.branchData : null;
        const nodes = branchData && isPlainObject(branchData.nodes) ? branchData.nodes : null;
        const node = nodes === null ? null : nodes[nodeId];
        if (!isPlainObject(node)) return null;
        const meta = getNodeTypeMeta(typeof node.node_type === 'string' ? node.node_type : '');
        const title = typeof node.name === 'string' && node.name.length > 0 ? node.name : nodeId;
        return {
            icon: meta.icon,
            title,
            colorToken: getCategoryToken(meta.category),
        };
    }

    _panelHeader() {
        const state = editorState(this._editor.state);
        const selectedNodeId = state.selectedNodeId;
        if (typeof selectedNodeId === 'string' && selectedNodeId.length > 0) {
            return this._panelHeaderForNode(selectedNodeId, state);
        }
        const selectedResourceId = state.selectedResourceId;
        if (typeof selectedResourceId === 'string' && selectedResourceId.length > 0) {
            const branchData = isPlainObject(state.branchData) ? state.branchData : null;
            const resources = branchData !== null && isPlainObject(branchData.resources) ? branchData.resources : null;
            const resource = resources === null ? null : resources[selectedResourceId];
            const resourceRecord = isPlainObject(resource) ? resource : null;
            const title = resourceRecord !== null && typeof resourceRecord.name === 'string' && resourceRecord.name.length > 0
                ? resourceRecord.name
                : selectedResourceId;
            return {
                icon: 'box',
                title,
                colorToken: getCategoryToken('flow'),
            };
        }
        return null;
    }

    _onPaletteInsert(event: CustomEvent<Parameters<FlowsFlowCanvas['insertFromPalette']>[0]>) {
        const canvas = this.renderRoot.querySelector('flows-flow-canvas');
        if (!(canvas instanceof FlowsFlowCanvas)) throw new Error('Editor canvas required for palette insert');
        this._paletteOpen = false;
        this._flowSettingsOpen = false;
        canvas.insertFromPalette(event.detail);
    }

    _onToggleFlowSettings() {
        this._paletteOpen = false;
        this._flowSettingsOpen = !this._flowSettingsOpen;
    }

    _onToggleNodeAiHelper() {
        const state = editorState(this._editor.state);
        if (!(state).selectedNodeId) {
            return;
        }
        this._nodeAiHelperOpen = !this._nodeAiHelperOpen;
    }

    _onCloseFloatingPanel(nodeId?: string) {
        if (typeof nodeId === 'string' && nodeId.length > 0) {
            if (this._nodeAiHelperOpen && (editorState(this._editor.state)).selectedNodeId === nodeId) {
                this._nodeAiHelperOpen = false;
            }
            (this._editor.closePanel({ nodeId }));
            return;
        }
        this._nodeAiHelperOpen = false;
        (this._editor.closePanel({}));
    }

    _onPanelLayoutChange(nodeId: string, e: CustomEvent) {
        const layout = e.detail;
        if (!layout || typeof layout !== 'object') {
            return;
        }
        (this._editor.setPropertyPanelLayout({ nodeId, layout }));
    }

    _onPanelActivate(nodeId: string) {
        (this._editor.selectNode({ nodeId }));
    }

    _renderNodeFloatingPanels(state: Record<string, unknown>) {
        const openIds = Array.isArray(state.openNodePanelIds) ? state.openNodePanelIds : [];
        if (openIds.length === 0) {
            return '';
        }
        const layouts = isPlainObject(state.propertyPanelLayouts) ? state.propertyPanelLayouts : {};
        const selectedNodeId = typeof state.selectedNodeId === 'string' ? state.selectedNodeId : '';
        return openIds.map((nodeId: string) => {
            const header = this._panelHeaderForNode(nodeId, state);
            if (!header) {
                return '';
            }
            const layout = isPlainObject(layouts[nodeId]) ? layouts[nodeId] : {};
            const collapsed = layout.collapsed === true;
            const isActive = nodeId === selectedNodeId && !collapsed;
            const nodeAiOpen = Boolean(isActive && this._nodeAiHelperOpen);
            return html`
                <flows-floating-panel
                    panel-id=${nodeId}
                    header-icon=${header.icon}
                    header-title=${header.title}
                    color-token=${header.colorToken}
                    .layout=${layout}
                    ?show-backdrop=${isActive}
                    ?ai-enabled=${isActive}
                    ?ai-active=${nodeAiOpen}
                    @layout-change=${(e: CustomEvent) => this._onPanelLayoutChange(nodeId, e)}
                    @activate=${() => this._onPanelActivate(nodeId)}
                    @node-ai-helper-toggle=${this._onToggleNodeAiHelper}
                    @close=${() => this._onCloseFloatingPanel(nodeId)}
                >
                    ${isActive
                        ? html`
                            <flows-property-panel
                                slot="editor"
                                .flowId=${this.flowId}
                                .branchId=${this.branchId}
                                .nodeId=${nodeId}
                            ></flows-property-panel>
                            ${nodeAiOpen
                                ? html`
                                    <flows-node-ai-helper
                                        slot="assistant"
                                        .flowId=${this.flowId}
                                        .branchId=${this.branchId}
                                        .nodeId=${nodeId}
                                    ></flows-node-ai-helper>
                                `
                                : nothing}
                        `
                        : nothing}
                </flows-floating-panel>
            `;
        });
    }

    _renderResourceFloatingPanel(state: Record<string, unknown>) {
        const header = this._panelHeader();
        if (!header || !state.selectedResourceId) {
            return '';
        }
        return html`
            <flows-floating-panel
                panel-id=${`resource:${state.selectedResourceId}`}
                header-icon=${header.icon}
                header-title=${header.title}
                color-token=${header.colorToken}
                ?show-backdrop=${true}
                @close=${() => this._onCloseFloatingPanel()}
            >
                <flows-resource-property-panel .flowId=${this.flowId}></flows-resource-property-panel>
            </flows-floating-panel>
        `;
    }

    _renderPropertyPanel() {
        const state = editorState(this._editor.state);
        return html`
            ${this._renderNodeFloatingPanels(state)}
            ${this._renderResourceFloatingPanel(state)}
        `;
    }

    _renderRightRail() {
        if (!this.flowId || !this._flowSettingsOpen) return '';
        return html`
            <div class="editor-right-rail">
                <flows-flow-property-panel @close=${this._onDismissFlowSettingsBackdrop} .flowId=${this.flowId} .branchId=${this.branchId}></flows-flow-property-panel>
            </div>
        `;
    }

    _branchDisplayLabel() {
        if (this.blank) return this.t('flow_create_modal.blank');
        if (this.branchId === 'base') {
            return this.t('branches_tabs.base');
        }
        const listed = asArray(this._flows.items).find((item) => isPlainObject(item) && item.flow_id === this.flowId);
        const flow = this._flows.byId && isPlainObject(this._flows.byId[this.flowId])
            ? this._flows.byId[this.flowId]
            : listed;
        const branches = isPlainObject(flow) && isPlainObject(flow.branches) ? flow.branches : null;
        const branch = branches === null ? null : branches[this.branchId];
        if (isPlainObject(branch) && typeof branch.name === 'string' && branch.name.length > 0) {
            return branch.name;
        }
        if (typeof this.branchId === 'string' && this.branchId.length > 0) {
            return this.branchId;
        }
        return '';
    }

    _isAgentLayoutActive(state: Record<string, unknown>) {
        const branchData = isPlainObject(state.branchData) ? state.branchData : null;
        if (branchData === null || !isAgentFocusEligible(branchData)) {
            return false;
        }
        return state.editorLayout === EDITOR_LAYOUT_AGENT;
    }

    _switchToAgentLayout() {
        if (typeof this.flowId !== 'string' || this.flowId.length === 0) {
            throw new Error('FlowEditorPage: flowId is required to switch to agent layout');
        }
        writeEditorLayoutPreference(this.flowId, EDITOR_LAYOUT_AGENT);
        (this._editor.setEditorLayout({ layout: EDITOR_LAYOUT_AGENT }));
    }

    _renderCanvasLayoutToggle(state: Record<string, unknown>) {
        const branchData = isPlainObject(state.branchData) ? state.branchData : null;
        if (branchData === null || !isAgentFocusEligible(branchData)) {
            return '';
        }
        if (state.editorLayout === EDITOR_LAYOUT_AGENT) {
            return '';
        }
        return html`
            <platform-button
                class="layout-toggle-float"
                variant="secondary"
                density="compact"
                icon-only
                title=${this.t('agent_focus.to_agent')}
                aria-label=${this.t('agent_focus.to_agent_aria')}
                @click=${() => this._switchToAgentLayout()}
            >
                <platform-icon name="llm_node" size="18"></platform-icon>
            </platform-button>
        `;
    }

    _resolvedInterfaceConfig(state: Record<string, unknown>) {
        const flow = isPlainObject(state.flowConfig) ? state.flowConfig : null;
        if (!flow || !isPlainObject(flow.interface)) return null;
        if (!this.branchId || this.branchId === 'base') return flow.interface;
        const branches = isPlainObject(flow.branches) ? flow.branches : null;
        const branchValue = branches === null ? null : branches[this.branchId];
        const branch = isPlainObject(branchValue) ? branchValue : null;
        return branch !== null && isPlainObject(branch.interface) ? branch.interface : flow.interface;
    }

    _interfaceDocumentKey() {
        const branch = !this.branchId || this.branchId === 'base' ? 'default' : this.branchId;
        return interfaceDocumentKey(this._auth.value, this.flowId, branch);
    }

    _interfaceHost(): FlowsInterfaceEditor | null {
        const host = this.renderRoot.querySelector('flows-interface-editor');
        if (host === null) {
            return null;
        }
        if (!(host instanceof FlowsInterfaceEditor)) {
            throw new Error('flow-editor-page: interface editor required');
        }
        return host;
    }

    _interfaceDraftDirty() {
        const ui = requireInterfaceUi(this._interfaceUi.value);
        const history = interfaceHistory(ui);
        if (history === null || ui.documentKey !== this._interfaceDocumentKey()) return false;
        const published = this._resolvedInterfaceConfig(editorState(this._editor.state));
        return stableStringify(history.present) !== stableStringify(published);
    }

    _patchInterfaceConfig(config: unknown) {
        const state = editorState(this._editor.state);
        if (!isPlainObject(config)) {
            throw new Error('flow-editor-page: interface config must be a plain object');
        }
        const flowConfig = state.flowConfig;
        if (!isPlainObject(flowConfig)) {
            throw new Error('flow-editor-page: interface patch requires loaded flowConfig');
        }
        if (!this.branchId || this.branchId === 'base') {
            this._editor.patchFlowConfig({ patch: { interface: config } });
        } else {
            const branches = isPlainObject(flowConfig.branches) ? flowConfig.branches : {};
            const currentBranch = branches[this.branchId];
            const branch = isPlainObject(currentBranch) ? currentBranch : { name: this.branchId };
            (this._editor.patchFlowConfig({ patch: { branches: { ...branches, [this.branchId]: { ...branch, interface: config } } } }));
        }
        this._scheduleDataflowRefresh(editorState(this._editor.state));
    }

    /** Коммит UI-черновика в flowConfig без PUT. */
    _onInterfaceChange(event: CustomEvent) {
        this._patchInterfaceConfig(event.detail.config);
    }

    _commitInterfaceFromSlice() {
        const ui = requireInterfaceUi(this._interfaceUi.value);
        const history = interfaceHistory(ui);
        if (history === null) return true;
        if (!this._interfaceDraftDirty()) return true;
        const problems = ui.problems;
        if (problems === undefined) throw new Error('flow-editor-page: interface problems required');
        if (hasBlockingProblems(problems)) {
            this.toast('interface_editor.publish_blocked', { type: 'error' });
            (this._editor.setWorkspace({ workspace: 'interface' }));
            return false;
        }
        this._patchInterfaceConfig(structuredClone(history.present));
        return true;
    }

    _commitInterfaceDraft() {
        const host = this._interfaceHost();
        if (host !== null) return host.commitDraft();
        return this._commitInterfaceFromSlice();
    }

    private _canvasHeader() {
        const data = this._editor.state.branchData;
        const empty = !data || !isPlainObject(data.nodes) || Object.keys(data.nodes).length === 0;
        const busy = this._flows.createInFlight;
        return html`<div class="toolbar-shell">
            <platform-field class="toolbar-context" mode="edit" input-type="text"
                .label=${this.t('flow_create_modal.field_name')} .value=${this._canvasName}
                ?disabled=${busy} @change=${(event: CustomEvent<{value: string}>) => {
                    this._canvasName = event.detail.value;
                }}></platform-field>
            <div class="toolbar-group toolbar-actions">
                <platform-button variant="secondary" ?disabled=${busy} @click=${this._saveCanvas}>
                    ${this.t('flow_create_modal.save_draft')}</platform-button>
                <platform-button variant="primary" data-action="create-canvas"
                    ?disabled=${busy || !this._canvasName.trim() || empty} @click=${this._createCanvas}>
                    ${this.t('common.action_create')}</platform-button>
            </div>
            ${empty ? html`<span>${this.t('flow_create_modal.first_node')}</span>` : nothing}
        </div>`;
    }

    private _saveCanvas() {
        const data = this._editor.state.branchData;
        if (!data || !this.blank || this._editor.state.flowId !== this.flowId) return;
        try {
            writeGraphDraft(this._graphKey(), 'canvas', data, this._canvasName);
            this._lastGraph = data;
            this._draftNotice = null;
            this.toast('flow_create_modal.draft_saved');
        } catch (error) {
            if (!(error instanceof DOMException)) throw error;
            this._draftNotice = 'unavailable';
        }
    }

    private async _createCanvas() {
        const data = this._editor.state.branchData;
        const name = this._canvasName.trim();
        const flowId = this.flowId;
        if (!this.blank || this._flows.createInFlight || !name || !data || !isPlainObject(data.nodes)
            || this._editor.state.flowId !== flowId) return;
        const ids = Object.keys(data.nodes);
        const entry = ids.length === 1 ? ids[0] : data.entry;
        if (typeof entry !== 'string' || !Object.hasOwn(data.nodes, entry)) {
            this._publishFailure = this.t('flow_create_modal.pick_entry');
            return;
        }
        const key = this._graphKey();
        this._publishFailure = null;
        const id = await this._flows.createAndWait({
            flow_id: flowId, name, description: '', nodes: data.nodes, edges: data.edges, entry,
            resources: data.resources, variables: data.variables, branches: {}, triggers: {}, tags: [],
        });
        if (!this.isConnected || this._graphKey() !== key) return;
        if (id !== flowId) {
            this._publishFailure = this.t('flow_create_modal.submit_failed');
            return;
        }
        clearGraphDraft(key);
        this._graphScope = null;
        this._editor.setDirty({ dirty: false });
        this._flows.get(flowId);
        this.navigate('flow_editor', { flowId });
    }

    _onEditorSave() {
        void this._publishEditor();
    }

    async _publishEditor(): Promise<boolean> {
        if (this._flowUpdate.busy || this._editor.state.isSaving) return false;
        const documentKey = this._interfaceDocumentKey();
        this._publishFailure = null;
        const hadInterfaceDraft = this._interfaceDraftDirty();
        if (!this._commitInterfaceDraft()) return false;
        const submitted = this._resolvedInterfaceConfig(editorState(this._editor.state));
        const saved = await saveEditorFlow(this._editor, this._flowUpdate, this.flowId);
        if (!saved) {
            if (documentKey === this._interfaceDocumentKey()) this._publishFailure = this._flowUpdate.error;
            return false;
        }
        acknowledgeDraft(documentKey, submitted);
        if (this._graphScope !== null && documentKey === this._interfaceDocumentKey()) {
            if (this._editor.state.isDirty) {
                this._lastGraph = null;
                this._cacheGraph();
            } else {
                try {
                    clearGraphDraft(this._graphScope);
                    this._draftNotice = null;
                } catch (error) {
                    if (!(error instanceof DOMException)) throw error;
                    this._draftNotice = 'unavailable';
                }
            }
        }
        if (hadInterfaceDraft) this.toast('interface_editor.published');
        return true;
    }

    async _togglePreview(preview: boolean, host: FlowsInterfaceEditor) {
        if (preview && (this._editor.state.isDirty || this._interfaceDraftDirty())) {
            if (!await this._publishEditor()) return;
            if (!host.isConnected || this._editor.state.isDirty || this._interfaceDraftDirty()) return;
        }
        host.setCanvasPreview(preview);
    }

    _onInterfaceProblemSelect(event: CustomEvent) {
        const pageId = event.detail && event.detail.pageId;
        const blockId = event.detail && event.detail.blockId;
        if (typeof pageId === 'string' && pageId.length > 0) (this._interfaceUi.selectPage({ pageId }));
        if (typeof blockId === 'string' && blockId.length > 0) (this._interfaceUi.selectBlock({ blockId }));
    }

    _renderInterfaceToolbar() {
        const ui = requireInterfaceUi(this._interfaceUi.value);
        const history = interfaceHistory(ui);
        const canUndo = historyCount(history, 'past') > 0;
        const canRedo = historyCount(history, 'future') > 0;
        const hasSelection = typeof ui.selectedBlockId === 'string' && ui.selectedBlockId !== '';
        const host = () => {
            const editor = this._interfaceHost();
            if (editor === null) {
                throw new Error('flow-editor-page: interface editor required');
            }
            return editor;
        };
        return html`
            <flows-interface-toolbar
                slot="workspace-tools"
                .canUndo=${canUndo}
                .canRedo=${canRedo}
                .viewport=${ui.viewport}
                .preview=${ui.preview}
                .needsSave=${this._editor.state.isDirty === true || this._interfaceDraftDirty()}
                .saving=${this._flowUpdate.busy}
                .hasSelection=${hasSelection}
                .assistBusy=${this._assistOp.busy}
                @editor-undo=${() => host().undo()}
                @editor-redo=${() => host().redo()}
                @editor-viewport=${(event: Event) => host().setViewport(editorDetail(event, 'viewport').viewport)}
                @editor-preview=${(event: Event) => {
                    const preview = editorDetail(event, 'preview').preview;
                    if (typeof preview !== 'boolean') throw new Error('flow-editor-page: preview must be boolean');
                    void this._togglePreview(preview, host());
                }}
                @editor-templates=${() => host().openTemplates()}
                @editor-assist=${(event: Event) => {
                    const detail = editorDetail(event, 'assist');
                    void host().assist(detail.instruction, detail.scope);
                }}
            ></flows-interface-toolbar>
        `;
    }

    _renderWorkspaceShell(state: Record<string, unknown>) {
        const workspace = state.workspace;
        if (workspace !== 'logic' && workspace !== 'interface' && workspace !== 'run') {
            throw new Error(`flow-editor-page: unsupported workspace ${String(workspace)}`);
        }
        if (workspace === 'interface') {
            return html`
                    <div class="interface-host"><flows-interface-editor
                        .interfaceConfig=${this._resolvedInterfaceConfig(state)}
                        .flowId=${this.flowId}
                        .branchId=${this.branchId === 'base' ? 'default' : this.branchId}
                        @interface-change=${this._onInterfaceChange}
                    ></flows-interface-editor></div>
                `;
        }
        const agentLayout = !this.blank && this._isAgentLayoutActive(state);
        const dismissSafe = this._flowSettingsOpen ? 'flow-settings-dismiss-safe' : '';
        return html`
                ${agentLayout
                    ? ''
                    : html`
                        <platform-button class="palette-toggle" data-action="toggle-palette" aria-controls="node-palette" variant="secondary"
                            aria-expanded=${this._paletteOpen ? 'true' : 'false'}
                            @click=${() => { this._paletteOpen = !this._paletteOpen; }}>
                            <platform-icon name=${this._paletteOpen ? 'close' : 'plus'} size="16"></platform-icon>
                            ${this.t('node_types_sidebar.palette_toggle')}
                        </platform-button>
                        ${this._paletteOpen ? html`<div class="palette-dismiss" @click=${() => { this._paletteOpen = false; }}></div>` : nothing}
                        <flows-node-types-sidebar id="node-palette"
                            class="workspace-palette ${dismissSafe}"
                            ?data-expanded=${this._paletteOpen}
                            @palette-insert=${this._onPaletteInsert}
                            @keydown=${(event: KeyboardEvent) => {
                                if (event.key === 'Escape' && this._paletteOpen) {
                                    event.preventDefault();
                                    event.stopPropagation();
                                    this._paletteOpen = false;
                                    this.renderRoot.querySelector<HTMLElement>('.palette-toggle')?.focus();
                                }
                            }}
                            flow-id=${this.blank ? '' : this.flowId}
                            ?flow-settings-active=${this._flowSettingsOpen}
                            @toggle-flow-settings=${() => this._onToggleFlowSettings()}
                        ></flows-node-types-sidebar>
                    `}
                ${agentLayout
                    ? html`
                        <div class="agent-studio-host">
                            <flows-agent-focus-studio
                                .flowId=${this.flowId}
                                .branchId=${this.branchId}
                                @toggle-flow-settings=${() => this._onToggleFlowSettings()}
                            ></flows-agent-focus-studio>
                            ${this.blank ? nothing : html`<flows-execution-panel .flowId=${this.flowId} .branchId=${this.branchId}></flows-execution-panel>`}
                        </div>
                    `
                    : html`
                        <div class="canvas-host">
                            <flows-flow-canvas .flowId=${this.flowId} .branchId=${this.branchId}></flows-flow-canvas>
                            <flows-bottom-toolbar></flows-bottom-toolbar>
                            ${this.blank ? nothing : html`<flows-execution-panel .flowId=${this.flowId} .branchId=${this.branchId}></flows-execution-panel>`}
                            ${this.blank ? nothing : this._renderCanvasLayoutToggle(state)}
                            ${this._renderPropertyPanel()}
                        </div>
                    `}
                ${this._renderRightRail()}
                `;
    }

    override render(): TemplateResult {
        this._scheduleDataflowRefresh(editorState(this._editor.state));
        const dismissSafe = this._flowSettingsOpen ? 'flow-settings-dismiss-safe' : '';
        const state = editorState(this._editor.state);
        return html`
            ${this._flowSettingsOpen
                ? html`<div class="flow-settings-dismiss-layer" @click=${() => this._onDismissFlowSettingsBackdrop()}></div>`
                : ''}
            <div class="editor-chrome">
                ${this.blank ? html`
                    <div class="editor-breadcrumbs">
                        <platform-breadcrumbs compact current-label=${this._branchDisplayLabel()}></platform-breadcrumbs>
                    </div>
                ` : nothing}
                <div class="editor-chrome-bar">
                    ${this.blank ? this._canvasHeader() : html`<flows-editor-header
                        class="editor-chrome-panel ${dismissSafe}"
                        .breadcrumbLabel=${this._branchDisplayLabel()}
                        .flowId=${this.flowId}
                        .branchId=${this.branchId}
                        .interfaceDirty=${this._interfaceDraftDirty()}
                        .interfaceProblems=${requireInterfaceUi(this._interfaceUi.value).problems}
                        @editor-save=${this._onEditorSave}
                        @interface-problem-select=${this._onInterfaceProblemSelect}
                    >${(state).workspace === 'interface' ? this._renderInterfaceToolbar() : nothing}</flows-editor-header>`}
                </div>
            </div>
            ${this._draftNotice ? html`
                <div class="draft-notice" role="status">
                    <platform-icon name="info" size="16"></platform-icon>
                    <span>${this._draftNotice === 'restored' ? this.t('editor_header.draft_restored')
                        : this._draftNotice === 'secret' ? this.t('editor_header.draft_secret')
                        : this._draftNotice === 'conflict' ? this.t('editor_header.draft_conflict')
                        : this.t('editor_header.draft_unavailable')}</span>
                </div>` : nothing}
            ${this._publishFailure ? html`
                <div class="publish-error" role="alert">
                    <platform-icon name="alert-circle" size="16"></platform-icon>
                    <span>${this.t('editor_header.publish_failed')} ${this._publishFailure}</span>
                </div>` : nothing}
            <div class="editor-shell workspace-with-palette" ?inert=${this.blank && this._flows.createInFlight}>
                ${this._renderWorkspaceShell(state)}
            </div>
        `;
    }
}

customElements.define('flow-editor-page', FlowEditorPage);
