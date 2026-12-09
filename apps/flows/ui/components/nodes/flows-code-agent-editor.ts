/**
 * flows-code-agent-editor — инспектор ноды code_agent.
 * Сценарий: вставил ссылку (git или архив) → Импорт → «Определено: язык» → Применить → Собрать.
 * Детект — предложение с evidence; в конфиг значения пишутся явно по кнопке «Применить».
 */

import type { AuthUser } from '@platform/lib/events/reducers/auth.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { OpController } from '@platform/lib/base/use-resource.js';
import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-json-editor.js';
import '@platform/lib/components/platform-spinner.js';
import { buildCodeAgentSourceFileCreateSpecJson } from '@platform/lib/utils/file-create-spec.js';
import { buildDocumentsCatalogEntryUrl } from '@platform/lib/utils/build-service-entry-url.js';
import { getActivePlatformNamespaceName } from '@platform/lib/utils/platform-namespace.js';
import { glassStyles } from '@platform/lib/styles/shared/glass.styles.js';
import { commitShaFromGitUrl } from '../../_helpers/code-agent-git.js';
import { parseJsonStringList } from '../../_helpers/code-agent-json-list.js';
import { splitCommandLine, joinArgv } from '../../_helpers/code-agent-command.js';
import { isPlainObject } from '../../_helpers/flows-resolvers.js';
import './flows-base-node-editor.js';
import '../editors/flows-state-mapping-editor.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';

interface CodeAgentTreeFile {
    kind: 'file';
    title: string;
}

interface CodeAgentTreeDir {
    kind: 'dir';
    title: string;
    children: CodeAgentTreeNode[];
}

type CodeAgentTreeNode = CodeAgentTreeFile | CodeAgentTreeDir;

interface DetectionView {
    language: string;
    evidence: string[];
    suggestedArgv: string[];
    suggestedKind: string;
    suggestedListenPort: number | null;
    apt: string[];
    warnings: string[];
}

function configRecord(value: unknown): Record<string, unknown> {
    if (!isPlainObject(value)) return {};
    return value;
}

function configText(cfg: Record<string, unknown>, key: string): string {
    const value = cfg[key];
    return typeof value === 'string' ? value : '';
}

function configNumber(cfg: Record<string, unknown>, key: string): number | null {
    const value = cfg[key];
    return typeof value === 'number' ? value : null;
}

function jsonListText(value: unknown, skipEmpty: boolean): string {
    if (!Array.isArray(value)) return '';
    if (skipEmpty && value.length === 0) return '';
    return JSON.stringify(value);
}

function elementRenderRoot(host: Element, label: string): ParentNode {
    if (!('renderRoot' in host)) {
        throw new Error(`flows-code-agent-editor: ${label} render root required`);
    }
    const root = host.renderRoot;
    if (root instanceof ShadowRoot || root instanceof HTMLElement || root instanceof DocumentFragment) {
        return root;
    }
    throw new Error(`flows-code-agent-editor: ${label} render root required`);
}

function stringListOf(value: unknown): string[] {
    if (!Array.isArray(value)) return [];
    const out: string[] = [];
    for (const item of value) {
        if (typeof item === 'string') out.push(item);
    }
    return out;
}

function detectionFromStatus(status: Record<string, unknown> | null): DetectionView | null {
    if (status === null) return null;
    const raw = status.detection;
    if (!isPlainObject(raw)) return null;
    const language = typeof raw.language === 'string' ? raw.language : '';
    if (language.length === 0) return null;
    const kind = typeof raw.suggested_kind === 'string' ? raw.suggested_kind : 'cli';
    const listenPort = typeof raw.suggested_listen_port === 'number' ? raw.suggested_listen_port : null;
    return {
        language,
        evidence: stringListOf(raw.evidence),
        suggestedArgv: stringListOf(raw.suggested_argv),
        suggestedKind: kind,
        suggestedListenPort: listenPort,
        apt: stringListOf(raw.apt),
        warnings: stringListOf(raw.warnings),
    };
}

function countTreeFiles(nodes: readonly CodeAgentTreeNode[]): number {
    let count = 0;
    for (const node of nodes) {
        if (node.kind === 'file') {
            count += 1;
        } else {
            count += countTreeFiles(node.children);
        }
    }
    return count;
}

function isArchiveUrl(text: string): boolean {
    const lowered = text.trim().toLowerCase().split('?')[0] ?? '';
    return lowered.endsWith('.zip') || lowered.endsWith('.tar.gz') || lowered.endsWith('.tgz');
}

export class FlowsCodeAgentEditor extends PlatformElement {
    static i18nNamespace = 'flows';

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
        _tree: { state: true },
        _status: { state: true },
        _draftSourceUrl: { state: true },
        _draftSourceSha: { state: true },
        _draftCommandText: { state: true },
        _draftEgressText: { state: true },
        _treeLoading: { state: true },
        _buildLogLines: { state: true },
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
    declare _tree: CodeAgentTreeNode[] | null;
    declare _status: Record<string, unknown> | null;
    declare _draftSourceUrl: string | null;
    declare _draftSourceSha: string | null;
    declare _draftCommandText: string | null;
    declare _draftEgressText: string | null;
    declare _treeLoading: boolean;
    declare _buildLogLines: string[];
;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        glassStyles,
        css`
            :host { display: block; height: 100%; min-height: 0; }
            .stack {
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
            }
            .section {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
            }
            .section-title {
                margin: 0;
                font-size: var(--text-xs);
                font-weight: 600;
                letter-spacing: 0.04em;
                text-transform: uppercase;
                color: var(--text-tertiary);
            }
            .hero-card {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                padding: var(--space-3);
                border: 1px solid var(--border-subtle);
                border-radius: var(--radius-md);
                background: var(--glass-solid-medium);
            }
            .hero-row {
                display: grid;
                grid-template-columns: minmax(0, 1fr) auto;
                gap: var(--space-2);
                align-items: end;
            }
            .or-line {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                color: var(--text-tertiary);
                font-size: var(--text-xs);
            }
            .or-line::before,
            .or-line::after {
                content: '';
                flex: 1;
                border-top: 1px solid var(--border-subtle);
            }
            .dropzone {
                display: flex;
                flex-direction: column;
                align-items: stretch;
                gap: var(--space-2);
                padding: var(--space-3);
                border: 1px dashed var(--border-subtle);
                border-radius: var(--radius-md);
                background: var(--bg-elevated);
                cursor: pointer;
            }
            .dropzone-actions {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-2);
            }
            .detection-card {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                padding: var(--space-3);
                border: 1px solid var(--accent-border, var(--border-subtle));
                border-radius: var(--radius-md);
                background: var(--glass-solid-medium);
            }
            .detection-head {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                flex-wrap: wrap;
            }
            .detection-language {
                font-size: var(--text-sm);
                font-weight: var(--font-semibold);
                color: var(--text-primary);
            }
            .detection-kind {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
            }
            .detection-command {
                font-family: var(--font-mono);
                font-size: var(--text-sm);
                padding: var(--space-1) var(--space-2);
                border-radius: var(--radius-sm);
                background: var(--bg-elevated);
                color: var(--text-primary);
                overflow-wrap: anywhere;
            }
            .evidence-list {
                margin: 0;
                padding-left: var(--space-4);
                font-size: var(--text-xs);
                color: var(--text-secondary);
            }
            .evidence-list li {
                margin: var(--space-1) 0;
            }
            .warnings-list {
                margin: 0;
                padding-left: var(--space-4);
                font-size: var(--text-xs);
                color: var(--warning);
            }
            .apt-chips {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-1);
            }
            .apt-chip {
                font-family: var(--font-mono);
                font-size: var(--text-xs);
                padding: 0 var(--space-1);
                border-radius: var(--radius-sm);
                border: 1px solid var(--border-subtle);
                color: var(--text-secondary);
            }
            .detection-actions {
                display: flex;
                align-items: center;
                gap: var(--space-2);
            }
            .applied-mark {
                font-size: var(--text-xs);
                color: var(--success);
            }
            .argv-preview {
                font-family: var(--font-mono);
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                overflow-wrap: anywhere;
                margin: 0;
            }
            .tree-collapse summary {
                cursor: pointer;
                font-size: var(--text-xs);
                color: var(--text-secondary);
                user-select: none;
            }
            .tree-collapse summary:hover {
                color: var(--text-primary);
            }
            .tree {
                margin: 0;
                padding: 0;
                font-size: var(--text-sm);
                color: var(--text-secondary);
                max-height: 14rem;
                overflow: auto;
            }
            .tree ul {
                margin: 0;
                padding-left: var(--space-4);
            }
            .tree li {
                margin: var(--space-1) 0;
            }
            .tree-loading {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                color: var(--text-tertiary);
                font-size: var(--text-sm);
            }
            .status-line {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                line-height: 1.4;
                margin: 0;
            }
            .open-docs {
                font-size: var(--text-sm);
                align-self: flex-start;
            }
            .status-card {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                padding: var(--space-3);
                border: 1px solid var(--border-subtle);
                border-radius: var(--radius-md);
                background: var(--glass-solid-medium);
            }
            .status-row {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                flex-wrap: wrap;
            }
            .status-dot {
                width: 0.6rem;
                height: 0.6rem;
                border-radius: 50%;
                background: var(--text-tertiary);
                flex-shrink: 0;
            }
            .status-dot.ready {
                background: var(--success);
            }
            .status-dot.building {
                background: var(--warning);
            }
            .status-dot.failed {
                background: var(--error);
            }
            .status-text {
                font-size: var(--text-sm);
                color: var(--text-primary);
                font-weight: var(--font-semibold);
            }
            .build-error {
                font-size: var(--text-xs);
                color: var(--error);
                overflow-wrap: anywhere;
                white-space: pre-wrap;
                margin: 0;
                max-height: 8rem;
                overflow-y: auto;
            }
            .build-log-tail {
                margin: var(--space-2, 8px) 0 0;
                padding: var(--space-2, 8px) var(--space-3, 10px);
                max-height: 130px;
                overflow: hidden;
                overflow-y: auto;
                background: var(--glass-solid-medium);
                border: 1px solid var(--glass-border-subtle);
                border-radius: 8px;
                font-family: var(--font-mono);
                font-size: 11px;
                line-height: 1.5;
                white-space: pre-wrap;
                word-break: break-all;
            }
            .build-log-hint {
                opacity: 0.7;
                font-size: 11px;
            }
            .row-2 {
                display: grid;
                grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
                gap: var(--space-2);
                align-items: end;
            }
            details.metadata-block {
                padding: var(--space-2) var(--space-3);
                border-radius: var(--radius-md);
            }
            details.metadata-block summary {
                cursor: pointer;
                font-size: var(--text-sm);
                font-weight: var(--font-semibold);
                color: var(--text-secondary);
            }
            .field-hint {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                margin: var(--space-2) 0;
                line-height: 1.35;
            }
            @media (max-width: 640px) {
                .hero-row,
                .row-2 {
                    grid-template-columns: minmax(0, 1fr);
                }
            }
        `,
    ];
    private _importGitOp: OpController;
    private _importArchiveOp: OpController;
    private _rebuildOp: OpController;
    private _statusOp: OpController;
    private _guestLogsOp: OpController;
    private _catalogItemsOp: OpController;
    private _fileUpload: OpController;
    private _authSel: SelectController<AuthUser | null>;
    private _statusPollTimer: ReturnType<typeof setTimeout> | null = null;

    constructor() {
        super();
        this.nodeId = '';
        this.flowId = '';
        this.branchId = '';
        this.nodeConfig = null;
        this.flowNodeType = 'code_agent';
        this.flowVariables = null;
        this.graphNodes = null;
        this.previewExecutionState = null;
        this.dataflowNode = null;
        this.embedded = false;
        this._tree = null;
        this._status = null;
        this._draftSourceUrl = null;
        this._draftSourceSha = null;
        this._draftCommandText = null;
        this._draftEgressText = null;
        this._treeLoading = false;
        this._buildLogLines = [];
        this._importGitOp = this.useOp('flows/code_agent_import_git');
        this._importArchiveOp = this.useOp('flows/code_agent_import_archive');
        this._rebuildOp = this.useOp('flows/code_agent_rebuild');
        this._statusOp = this.useOp('flows/code_agent_status');
        this._guestLogsOp = this.useOp('flows/code_agent_logs');
        this._catalogItemsOp = this.useOp('office/catalog_items');
        this._fileUpload = this.useOp('platform/file_create');
        this._authSel = this.select((state) => state.auth.user);
    }

    _emitPatch(patch: Record<string, unknown>) {
        this.emit('change', { nodeId: this.nodeId, patch });
    }

    _apiBranchId() {
        const raw = typeof this.branchId === 'string' ? this.branchId : '';
        if (raw.length === 0 || raw === 'base') {
            return 'default';
        }
        return raw;
    }

    _liveSourceUrl() {
        if (this._draftSourceUrl !== null) {
            return this._draftSourceUrl;
        }
        return configText(configRecord(this.nodeConfig), 'git_url');
    }

    _liveSourceSha() {
        if (this._draftSourceSha !== null) {
            return this._draftSourceSha;
        }
        return configText(configRecord(this.nodeConfig), 'source_sha');
    }

    _liveCommandText() {
        if (this._draftCommandText !== null) {
            return this._draftCommandText;
        }
        const argv = configRecord(this.nodeConfig).invoke_argv;
        if (!Array.isArray(argv)) return '';
        return joinArgv(argv);
    }

    _liveEgressText() {
        if (this._draftEgressText !== null) {
            return this._draftEgressText;
        }
        return jsonListText(configRecord(this.nodeConfig).egress_hosts, false);
    }

    _ingestBusy() {
        return Boolean(
            this._importGitOp.busy
            || this._importArchiveOp.busy
            || this._fileUpload.busy
            || this._treeLoading
        );
    }

    _catalogId() {
        const catalogId = configRecord(this.nodeConfig).catalog_id;
        if (typeof catalogId === 'string' && catalogId.length > 0) {
            return catalogId;
        }
        return '';
    }

    override disconnectedCallback(): void {
        if (this._statusPollTimer !== null) {
            clearTimeout(this._statusPollTimer);
            this._statusPollTimer = null;
        }
        super.disconnectedCallback();
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        if (changed.has('flowId') || changed.has('nodeId')) {
            this._draftSourceUrl = null;
            this._draftSourceSha = null;
            this._draftCommandText = null;
            this._draftEgressText = null;
            this._tree = null;
            this._status = null;
        }
        if (
            changed.has('nodeConfig')
            || changed.has('flowId')
            || changed.has('nodeId')
            || changed.has('branchId')
        ) {
            const catalogId = this._catalogId();
            if (catalogId.length > 0 && this.flowId && this.nodeId) {
                void this._reloadTree(catalogId);
                void this._reloadStatus();
            }
        }
    }

    async _loadCatalogTree(catalogId: string): Promise<CodeAgentTreeNode[]> {
        const items = await this._catalogItemsOp.run({ catalog_id: catalogId });
        if (!isPlainObject(items)) {
            throw new Error('flows-code-agent-editor: catalog items object required');
        }
        const catalogs = items.catalogs;
        const documents = items.documents;
        if (!Array.isArray(catalogs)) {
            throw new Error('flows-code-agent-editor: catalog items.catalogs array required');
        }
        if (!Array.isArray(documents)) {
            throw new Error('flows-code-agent-editor: catalog items.documents array required');
        }
        const nodes: CodeAgentTreeNode[] = [];
        for (const catalog of catalogs) {
            if (!isPlainObject(catalog)) {
                throw new Error('flows-code-agent-editor: catalog entry must be an object');
            }
            const childId = catalog.catalog_id;
            const title = catalog.title;
            if (typeof childId !== 'string' || childId.length === 0) {
                throw new Error('flows-code-agent-editor: child catalog_id required');
            }
            if (typeof title !== 'string' || title.length === 0) {
                throw new Error('flows-code-agent-editor: child catalog title required');
            }
            nodes.push({
                kind: 'dir',
                title,
                children: await this._loadCatalogTree(childId),
            });
        }
        for (const document of documents) {
            if (!isPlainObject(document)) {
                throw new Error('flows-code-agent-editor: document entry must be an object');
            }
            const title = document.title;
            if (typeof title !== 'string' || title.length === 0) {
                throw new Error('flows-code-agent-editor: document title required');
            }
            nodes.push({ kind: 'file', title });
        }
        return nodes;
    }

    async _reloadTree(catalogId: string) {
        this._treeLoading = true;
        try {
            this._tree = await this._loadCatalogTree(catalogId);
        } finally {
            this._treeLoading = false;
        }
    }

    async _reloadStatus() {
        const status = await this._statusOp.run({
            flow_id: this.flowId,
            node_id: this.nodeId,
            branch_id: this._apiBranchId(),
        });
        if (status === null) {
            this._status = null;
            return;
        }
        if (!isPlainObject(status)) {
            throw new Error('flows-code-agent-editor: status object required');
        }
        this._status = status;
        await this._reloadBuildLogTail();
        this._scheduleStatusPoll();
    }

    async _reloadBuildLogTail() {
        // Живой прогресс сборки: хвост docker build лога прямо в статус-карте —
        // разработчик видит, что происходит, не открывая полные логи.
        const buildStatus = isPlainObject(this._status) && typeof this._status.build_status === 'string'
            ? this._status.build_status
            : '';
        // Лог грузим при любом состоянии сборки кроме «ещё не собирали»:
        // быстрая закешированная сборка финиширует до первого опроса статуса —
        // building можно и не застать, а хвост лога показать нужно всё равно.
        if (buildStatus === 'none' || buildStatus === '') {
            return;
        }
        const result = await this._guestLogsOp.run({
            flow_id: this.flowId,
            node_id: this.nodeId,
        });
        if (!isPlainObject(result) || !Array.isArray(result.items)) {
            return;
        }
        const lines: string[] = [];
        for (const item of result.items) {
            if (!isPlainObject(item) || item.event !== 'build' || typeof item.line !== 'string') {
                continue;
            }
            lines.push(item.line);
        }
        this._buildLogLines = lines.slice(-6);
    }

    _scheduleStatusPoll() {
        if (this._statusPollTimer !== null) {
            clearTimeout(this._statusPollTimer);
            this._statusPollTimer = null;
        }
        // Сборка docker-образа идёт минуты в фоне фермы: rebuild отвечает
        // сразу, а редактор дожимает состояние опросом — спиннер статуса
        // честно показывает building до самого ready/failed.
        const buildStatus = isPlainObject(this._status) && typeof this._status.build_status === 'string'
            ? this._status.build_status
            : '';
        if (buildStatus !== 'building') {
            return;
        }
        this._statusPollTimer = setTimeout(() => {
            this._statusPollTimer = null;
            void this._reloadStatus();
        }, 3_000);
    }

    _onSourceUrl(e: CustomEvent) {
        const d = e.detail;
        if (d === null || typeof d !== 'object' || !('value' in d) || typeof d.value !== 'string') {
            throw new Error('flows-code-agent-editor: source url string required');
        }
        this._draftSourceUrl = d.value;
        if (isArchiveUrl(d.value)) {
            return;
        }
        const fromUrl = commitShaFromGitUrl(d.value);
        if (fromUrl.length > 0) {
            this._draftSourceSha = fromUrl;
            this._emitPatch({ git_url: d.value, source_sha: fromUrl });
            return;
        }
        this._emitPatch({ git_url: d.value, source_sha: null });
    }

    _onSourceSha(e: CustomEvent) {
        const d = e.detail;
        if (d === null || typeof d !== 'object' || !('value' in d) || typeof d.value !== 'string') {
            throw new Error('flows-code-agent-editor: source_sha string required');
        }
        this._draftSourceSha = d.value;
        this._emitPatch({ source_sha: d.value.length > 0 ? d.value : null });
    }

    _onLanguage(e: CustomEvent) {
        const d = e.detail;
        if (d === null || typeof d !== 'object' || !('value' in d) || typeof d.value !== 'string') {
            throw new Error('flows-code-agent-editor: language string required');
        }
        this._emitPatch({ language: d.value });
    }

    _onInvokeKind(e: CustomEvent) {
        const d = e.detail;
        if (d === null || typeof d !== 'object' || !('value' in d) || typeof d.value !== 'string') {
            throw new Error('flows-code-agent-editor: invoke_kind string required');
        }
        this._emitPatch({ invoke_kind: d.value });
    }

    _onCommandText(e: CustomEvent) {
        const d = e.detail;
        if (d === null || typeof d !== 'object' || !('value' in d) || typeof d.value !== 'string') {
            throw new Error('flows-code-agent-editor: command string required');
        }
        this._draftCommandText = d.value;
        const parsed = splitCommandLine(d.value);
        if (parsed.status !== 'ok') {
            return;
        }
        this._emitPatch({ invoke_argv: parsed.items });
    }

    _onListenPort(e: CustomEvent) {
        const d = e.detail;
        if (d === null || typeof d !== 'object' || !('value' in d)) {
            throw new Error('flows-code-agent-editor: invoke_listen_port value required');
        }
        const value = d.value;
        if (value === null || value === '') {
            this._emitPatch({ invoke_listen_port: null });
            return;
        }
        if (typeof value !== 'number' || !Number.isInteger(value) || value < 1 || value > 65535) {
            throw new Error('flows-code-agent-editor: invoke_listen_port must be an integer 1..65535');
        }
        this._emitPatch({ invoke_listen_port: value });
    }

    _onEgressHosts(e: CustomEvent) {
        const d = e.detail;
        if (d === null || typeof d !== 'object' || !('value' in d) || typeof d.value !== 'string') {
            throw new Error('flows-code-agent-editor: egress_hosts string required');
        }
        this._draftEgressText = d.value;
        const parsed = parseJsonStringList(d.value);
        if (parsed.status === 'empty') {
            this._emitPatch({ egress_hosts: [] });
            return;
        }
        if (parsed.status !== 'ok') {
            return;
        }
        this._emitPatch({ egress_hosts: parsed.items });
    }

    _onIdleTtl(e: CustomEvent) {
        const d = e.detail;
        if (d === null || typeof d !== 'object' || !('value' in d)) {
            throw new Error('flows-code-agent-editor: idle_ttl_seconds value required');
        }
        const value = d.value;
        if (value === null || value === '') {
            this._emitPatch({ idle_ttl_seconds: null });
            return;
        }
        if (typeof value !== 'number' || !Number.isInteger(value) || value < 1 || value > 86400) {
            throw new Error('flows-code-agent-editor: idle_ttl_seconds must be an integer 1..86400');
        }
        this._emitPatch({ idle_ttl_seconds: value });
    }

    _guestEnvKeyIsReserved(key: string) {
        const reservedPrefixes = ['OPENAI_', 'CAPABILITY_', 'PLATFORM_', 'GUEST_'];
        const reservedKeys = new Set([
            'PATH', 'HOME', 'LANG', 'PYTHONUNBUFFERED', 'PYTHONDONTWRITEBYTECODE',
            'PYTHONPATH', 'PYTHONHOME', 'OPENAI_API_KEY', 'OPENAI_BASE_URL',
            'CAPABILITY_URL', 'GUEST_LISTEN_PORT',
        ]);
        return reservedKeys.has(key) || reservedPrefixes.some((prefix) => key.startsWith(prefix));
    }

    _onGuestEnvMapping(e: CustomEvent) {
        const detail = e && typeof e === 'object' ? e.detail : null;
        if (!isPlainObject(detail) || !Object.prototype.hasOwnProperty.call(detail, 'mapping')) {
            return;
        }
        if (typeof e.stopPropagation === 'function') {
            e.stopPropagation();
        }
        const mapping = detail.mapping;
        if (!isPlainObject(mapping)) {
            throw new Error('flows-code-agent-editor: guest_env mapping must be an object');
        }
        const guestEnv: Record<string, string> = {};
        for (const [key, item] of Object.entries(mapping)) {
            if (!/^[A-Z][A-Z0-9_]*$/.test(key)) {
                throw new Error(`flows-code-agent-editor: guest_env key ${key} is invalid`);
            }
            if (this._guestEnvKeyIsReserved(key)) {
                throw new Error(`flows-code-agent-editor: guest_env key ${key} is reserved`);
            }
            if (typeof item !== 'string' || item.length === 0) {
                throw new Error(`flows-code-agent-editor: guest_env ${key} must be a non-empty string`);
            }
            guestEnv[key] = item;
        }
        this._emitPatch({ guest_env: guestEnv });
    }

    _onMetadataTemplate(parsed: unknown) {
        if (!isPlainObject(parsed)) {
            throw new Error('flows-code-agent-editor: metadata_template must be a JSON object');
        }
        this._emitPatch({ metadata_template: JSON.stringify(parsed, null, 2) });
    }

    _stateSuggestions() {
        const df = isPlainObject(this.dataflowNode) ? this.dataflowNode : null;
        const rows = df && Array.isArray(df.incoming_state) ? df.incoming_state : [];
        const writes = df && Array.isArray(df.writes) ? df.writes : [];
        const paths = [];
        for (const item of [...rows, ...writes]) {
            if (!item || typeof item.path !== 'string' || item.path.length === 0) continue;
            if (item.path.startsWith('variables.')) continue;
            paths.push(item.path);
        }
        return Array.from(new Set(paths));
    }

    _varSuggestions() {
        const df = isPlainObject(this.dataflowNode) ? this.dataflowNode : null;
        const rows = df && Array.isArray(df.incoming_state) ? df.incoming_state : [];
        const vars = [];
        for (const item of rows) {
            if (!item || typeof item.path !== 'string') continue;
            if (item.path.startsWith('variables.')) vars.push(item.path.slice('variables.'.length));
        }
        const fv = isPlainObject(this.flowVariables) ? this.flowVariables : {};
        for (const key of Object.keys(fv)) {
            vars.push(key);
        }
        return Array.from(new Set(vars));
    }

    _platformFieldInputValue(testid: string) {
        const host = this.renderRoot.querySelector(`[data-testid="${testid}"]`);
        if (host === null) {
            return null;
        }
        const stringFieldHost = elementRenderRoot(host, testid).querySelector('platform-field-string');
        if (!(stringFieldHost instanceof Element)) {
            throw new Error(`flows-code-agent-editor: ${testid} string field required`);
        }
        const input = elementRenderRoot(stringFieldHost, testid).querySelector('input.field-pill-input');
        if (!(input instanceof HTMLInputElement)) {
            throw new Error(`flows-code-agent-editor: ${testid} input required`);
        }
        return input.value;
    }

    async _onImportSource() {
        const fieldUrl = this._platformFieldInputValue('code-agent-source-url');
        if (typeof fieldUrl === 'string') {
            this._draftSourceUrl = fieldUrl;
        }
        const sourceUrl = this._liveSourceUrl().trim();
        if (sourceUrl.length === 0) {
            this.toast('code_agent_editor.toast_source_url_required', { type: 'error' });
            return;
        }
        if (isArchiveUrl(sourceUrl)) {
            await this._importArchiveUrl(sourceUrl);
            return;
        }
        await this._importGit(sourceUrl);
    }

    async _importArchiveUrl(url: string) {
        const imported = await this._importArchiveOp.run({
            flow_id: this.flowId,
            node_id: this.nodeId,
            branch_id: this._apiBranchId(),
            url,
        });
        if (imported === null) {
            return;
        }
        await this._reloadAfterMutation();
    }

    async _importGit(gitUrl: string) {
        const fieldSha = this._platformFieldInputValue('code-agent-source-sha');
        if (typeof fieldSha === 'string') {
            this._draftSourceSha = fieldSha;
        }
        const fromUrl = commitShaFromGitUrl(gitUrl);
        const sourceSha = (fromUrl.length > 0 ? fromUrl : this._liveSourceSha()).trim();
        if (fromUrl.length > 0) {
            this._draftSourceSha = fromUrl;
        }
        const imported = await this._importGitOp.run({
            flow_id: this.flowId,
            node_id: this.nodeId,
            branch_id: this._apiBranchId(),
            git_url: gitUrl,
            source_sha: sourceSha,
        });
        if (imported === null) {
            return;
        }
        if (!isPlainObject(imported) || typeof imported.source_sha !== 'string' || imported.source_sha.length === 0) {
            throw new Error('flows-code-agent-editor: import-git source_sha required');
        }
        this._draftSourceSha = imported.source_sha;
        this._emitPatch({ git_url: gitUrl, source_sha: imported.source_sha });
        await this._reloadAfterMutation();
    }

    async _reloadAfterMutation() {
        const catalogId = this._catalogId();
        if (catalogId.length > 0) {
            await this._reloadTree(catalogId);
        }
        await this._reloadStatus();
    }

    _onApplyDetection() {
        const detection = detectionFromStatus(isPlainObject(this._status) ? this._status : null);
        if (detection === null) {
            throw new Error('flows-code-agent-editor: detection required for apply');
        }
        if (detection.suggestedArgv.length === 0) {
            this.toast('code_agent_editor.toast_invoke_argv_required', { type: 'error' });
            return;
        }
        this._draftCommandText = joinArgv(detection.suggestedArgv);
        const patch: Record<string, unknown> = {
            language: detection.language,
            invoke_argv: detection.suggestedArgv,
            invoke_kind: detection.suggestedKind,
        };
        if (detection.suggestedListenPort !== null) {
            patch.invoke_listen_port = detection.suggestedListenPort;
        }
        this._emitPatch(patch);
        this.toast('code_agent_editor.toast_detection_applied', { type: 'success' });
    }

    _detectionApplied(detection: DetectionView): boolean {
        const cfg = configRecord(this.nodeConfig);
        const language = configText(cfg, 'language');
        if (language !== detection.language) return false;
        const argv = cfg.invoke_argv;
        if (!Array.isArray(argv)) return false;
        const current = stringListOf(argv);
        if (current.length !== detection.suggestedArgv.length) return false;
        for (let index = 0; index < current.length; index += 1) {
            if (current[index] !== detection.suggestedArgv[index]) return false;
        }
        return true;
    }

    async _onRebuild() {
        const catalogId = this._catalogId();
        if (catalogId.length === 0) {
            this.toast('code_agent_editor.toast_catalog_required', { type: 'error' });
            return;
        }
        const cfg = configRecord(this.nodeConfig);
        const language = cfg.language;
        if (typeof language !== 'string' || language.length === 0) {
            throw new Error('flows-code-agent-editor: language required for rebuild');
        }
        const invokeKind = cfg.invoke_kind;
        if (typeof invokeKind !== 'string' || invokeKind.length === 0) {
            throw new Error('flows-code-agent-editor: invoke_kind required for rebuild');
        }
        const argvParsed = splitCommandLine(this._liveCommandText());
        if (argvParsed.status === 'empty') {
            this.toast('code_agent_editor.toast_invoke_argv_required', { type: 'error' });
            return;
        }
        if (argvParsed.status !== 'ok') {
            this.toast('code_agent_editor.toast_invoke_argv_invalid', { type: 'error' });
            return;
        }
        const invokeArgv = argvParsed.items;
        const listenPort = cfg.invoke_listen_port;
        if (
            listenPort !== undefined
            && listenPort !== null
            && (typeof listenPort !== 'number' || !Number.isInteger(listenPort))
        ) {
            throw new Error('flows-code-agent-editor: invoke_listen_port must be int or null');
        }
        const egressParsed = parseJsonStringList(this._liveEgressText());
        let resolvedEgress;
        if (egressParsed.status === 'empty') {
            resolvedEgress = [];
        } else if (egressParsed.status !== 'ok') {
            this.toast('code_agent_editor.toast_egress_hosts_invalid', { type: 'error' });
            return;
        } else {
            resolvedEgress = egressParsed.items;
        }
        const rebuilt = await this._rebuildOp.run({
            flow_id: this.flowId,
            node_id: this.nodeId,
            branch_id: this._apiBranchId(),
            language,
            invoke_kind: invokeKind,
            invoke_argv: invokeArgv,
            invoke_listen_port: typeof listenPort === 'number' ? listenPort : null,
            egress_hosts: resolvedEgress,
            git_url: isArchiveUrl(this._liveSourceUrl()) ? '' : this._liveSourceUrl(),
            source_sha: this._liveSourceSha(),
        });
        if (rebuilt === null) {
            return;
        }
        await this._reloadStatus();
    }

    _onOpenLogs() {
        if (this.flowId.length === 0 || this.nodeId.length === 0) {
            throw new Error('flows-code-agent-editor: flowId and nodeId required for logs');
        }
        this.openModal('flows.logs', { flowId: this.flowId, nodeId: this.nodeId });
    }

    _relativeDirFromFile(file: File) {
        const relative = typeof file.webkitRelativePath === 'string' ? file.webkitRelativePath : '';
        if (relative.length === 0) {
            return '';
        }
        const parts = relative.split('/');
        if (parts.length < 2) {
            return '';
        }
        return parts.slice(0, -1).join('/');
    }

    async _uploadSourceFile(file: File, relativeDir: string) {
        const spec = buildCodeAgentSourceFileCreateSpecJson({
            flowId: this.flowId,
            nodeId: this.nodeId,
            relativeDir: relativeDir.length > 0 ? relativeDir : undefined,
        });
        const result = await this._fileUpload.run({ file, spec });
        if (!isPlainObject(result) || typeof result.file_id !== 'string' || result.file_id.length === 0) {
            throw new Error('flows-code-agent-editor: upload must return file_id');
        }
        return result.file_id;
    }

    async _ingestFiles(files: FileList | null) {
        if (files === null || files.length === 0) return;
        const list = Array.from(files);
        const first = list[0];
        if (first === undefined) throw new Error('flows-code-agent-editor: upload file required');
        const onlyArchive = list.length === 1 && /\.(zip|tar\.gz|tgz)$/i.test(first.name);
        if (onlyArchive) {
            const fileId = await this._uploadSourceFile(first, '');
            await this._importArchiveOp.run({
                flow_id: this.flowId,
                node_id: this.nodeId,
                branch_id: this._apiBranchId(),
                file_id: fileId,
            });
        } else {
            for (const file of list) {
                await this._uploadSourceFile(file, this._relativeDirFromFile(file));
            }
        }
        await this._reloadAfterMutation();
    }

    async _onPickFiles(e: Event) {
        const input = e.target;
        if (!(input instanceof HTMLInputElement)) {
            throw new Error('flows-code-agent-editor: file input required');
        }
        await this._ingestFiles(input.files);
        input.value = '';
    }

    _onDragOver(e: Event) {
        e.preventDefault();
    }

    async _onDrop(e: Event) {
        e.preventDefault();
        if (!(e instanceof DragEvent)) {
            throw new Error('flows-code-agent-editor: drop event required');
        }
        await this._ingestFiles(e.dataTransfer === null ? null : e.dataTransfer.files);
    }

    _clickHiddenInput(testid: string) {
        const input = this.renderRoot.querySelector(`[data-testid="${testid}"]`);
        if (!(input instanceof HTMLInputElement)) {
            throw new Error(`flows-code-agent-editor: ${testid} input required`);
        }
        input.click();
    }

    _documentsHref() {
        const catalogId = this._catalogId();
        if (catalogId.length === 0) {
            throw new Error('flows-code-agent-editor: catalog_id required for Documents link');
        }
        const user = this._authSel.value;
        const companyId = user && typeof user.company_id === 'string' ? user.company_id : '';
        if (companyId.length === 0) {
            throw new Error('flows-code-agent-editor: company_id required for Documents link');
        }
        return buildDocumentsCatalogEntryUrl(catalogId, getActivePlatformNamespaceName(companyId));
    }

    _renderTreeNodes(nodes: readonly CodeAgentTreeNode[]): TemplateResult {
        return html`
            <ul>
                ${nodes.map((node) => {
                    if (node.kind === 'dir') {
                        return html`<li>${node.title}/${this._renderTreeNodes(node.children)}</li>`;
                    }
                    return html`<li>${node.title}</li>`;
                })}
            </ul>
        `;
    }

    _renderTreeCollapsible() {
        const tree = Array.isArray(this._tree) ? this._tree : [];
        if (tree.length === 0) {
            return this._renderTree();
        }
        const count = countTreeFiles(tree);
        return html`
            <details class="tree-collapse" data-testid="code-agent-tree-details">
                <summary class="tree-summary">${this.t('code_agent_editor.tree_summary', { count: String(count) })}</summary>
                ${this._renderTree()}
            </details>
        `;
    }

    _renderTree() {
        const tree = this._tree;
        if (!Array.isArray(tree) || tree.length === 0) {
            return html`<p class="status-line">${this.t('code_agent_editor.tree_empty')}</p>`;
        }
        return html`<div class="tree">${this._renderTreeNodes(tree)}</div>`;
    }

    _languageLabel(language: string): string {
        const key = `code_agent_editor.language_${language}`;
        const translated = this.t(key);
        if (translated === key) {
            return language;
        }
        return translated;
    }

    _renderDetection() {
        const detection = detectionFromStatus(isPlainObject(this._status) ? this._status : null);
        if (detection === null) {
            const files = Array.isArray(this._tree) ? this._tree : [];
            if (files.length === 0) return nothing;
            return html`
                <div class="detection-card" data-testid="code-agent-detection-none">
                    <p class="status-line">${this.t('code_agent_editor.detection_none')}</p>
                </div>
            `;
        }
        const applied = this._detectionApplied(detection);
        return html`
            <div class="detection-card" data-testid="code-agent-detection">
                <div class="detection-head">
                    <span class="detection-language">${this.t('code_agent_editor.detection_title', { language: this._languageLabel(detection.language) })}</span>
                    ${detection.suggestedKind === 'a2a' ? html`
                        <span class="detection-kind">${this.t('code_agent_editor.detection_kind_a2a')}</span>
                    ` : nothing}
                </div>
                ${detection.suggestedArgv.length > 0 ? html`
                    <div>
                        <p class="status-line">${this.t('code_agent_editor.detection_command')}</p>
                        <div class="detection-command" data-testid="code-agent-detection-command">${joinArgv(detection.suggestedArgv)}</div>
                    </div>
                ` : nothing}
                ${detection.evidence.length > 0 ? html`
                    <div>
                        <p class="status-line">${this.t('code_agent_editor.detection_evidence_title')}</p>
                        <ul class="evidence-list">
                            ${detection.evidence.map((item) => html`<li>${item}</li>`)}
                        </ul>
                    </div>
                ` : nothing}
                ${detection.apt.length > 0 ? html`
                    <div>
                        <p class="status-line">${this.t('code_agent_editor.detection_apt')}</p>
                        <div class="apt-chips">
                            ${detection.apt.map((item) => html`<span class="apt-chip">${item}</span>`)}
                        </div>
                    </div>
                ` : nothing}
                ${detection.warnings.length > 0 ? html`
                    <div>
                        <p class="status-line">${this.t('code_agent_editor.detection_warnings_title')}</p>
                        <ul class="warnings-list">
                            ${detection.warnings.map((item) => html`<li>${item}</li>`)}
                        </ul>
                    </div>
                ` : nothing}
                <div class="detection-actions">
                    ${applied ? html`
                        <span class="applied-mark" data-testid="code-agent-detection-applied">${this.t('code_agent_editor.detection_applied')}</span>
                    ` : html`
                        <platform-button
                            data-testid="code-agent-detection-apply"
                            variant="primary"
                            density="compact"
                            ?disabled=${detection.suggestedArgv.length === 0}
                            @click=${() => this._onApplyDetection()}
                        >
                            ${this.t('code_agent_editor.detection_apply')}
                        </platform-button>
                    `}
                </div>
            </div>
        `;
    }

    _renderStatusPanel(buildStatus: string, digest: string, buildError: string) {
        const statusKey = `code_agent_editor.build_status_${buildStatus}`;
        const statusText = this.t(statusKey) === statusKey ? buildStatus : this.t(statusKey);
        return html`
            <div class="status-card" data-testid="code-agent-status-panel">
                <div class="status-row">
                    <span class="status-dot ${buildStatus}"></span>
                    <span class="status-text">${this.t('code_agent_editor.build_status')}: ${statusText}</span>
                    ${buildStatus === 'building' ? html`<platform-spinner size="xs"></platform-spinner>` : nothing}
                </div>
                ${buildStatus === 'ready' ? html`<p class="status-line">${this.t('code_agent_editor.status_ready_hint')}</p>` : nothing}
                ${buildStatus === 'failed' ? html`<p class="status-line">${this.t('code_agent_editor.status_failed_hint')}</p>` : nothing}
                ${this._buildLogLines.length > 0 && (buildStatus === 'building' || buildStatus === 'ready' || buildStatus === 'failed') ? html`
                    <pre class="build-log-tail" data-testid="code-agent-build-log-tail">${this._buildLogLines.join('\n')}</pre>
                    <p class="status-line build-log-hint">${this.t('code_agent_editor.build_log_hint')}</p>
                ` : nothing}
                ${digest.length > 0 ? html`<p class="status-line">${this.t('code_agent_editor.digest')}: ${digest}</p>` : nothing}
                ${buildError.length > 0 ? html`<pre class="build-error" data-testid="code-agent-build-error">${buildError}</pre>` : nothing}
                <div class="status-row">
                    <platform-button
                        data-testid="code-agent-rebuild"
                        variant="primary"
                        density="compact"
                        .loading=${this._rebuildOp.busy || buildStatus === 'building'}
                        ?disabled=${buildStatus === 'building'}
                        @click=${() => this._onRebuild()}
                    >
                        ${buildStatus === 'building'
                            ? this.t('code_agent_editor.build_status_building')
                            : buildStatus === 'none' || buildStatus === ''
                                ? this.t('code_agent_editor.build_now')
                                : this.t('code_agent_editor.rebuild')}
                    </platform-button>
                    <platform-button
                        data-testid="code-agent-logs"
                        variant="secondary"
                        density="compact"
                        @click=${() => this._onOpenLogs()}
                    >
                        ${this.t('code_agent_editor.open_logs')}
                    </platform-button>
                </div>
            </div>
        `;
    }

    override render(): TemplateResult {
        const cfg = configRecord(this.nodeConfig);
        const sourceUrl = this._liveSourceUrl();
        const sourceSha = this._liveSourceSha();
        const language = configText(cfg, 'language');
        const invokeKind = configText(cfg, 'invoke_kind');
        const commandText = this._liveCommandText();
        const commandParsed = splitCommandLine(commandText);
        const listenPort = configNumber(cfg, 'invoke_listen_port');
        const idleTtl = configNumber(cfg, 'idle_ttl_seconds');
        const egressText = this._liveEgressText();
        const guestEnv = isPlainObject(cfg.guest_env) ? cfg.guest_env : {};
        const metadataTemplateStr = configText(cfg, 'metadata_template').length > 0
            ? configText(cfg, 'metadata_template')
            : '{}';
        const catalogId = this._catalogId();
        const status = isPlainObject(this._status) ? this._status : null;
        const digest = status !== null && typeof status.image_digest === 'string' ? status.image_digest : '';
        const buildStatus = status !== null && typeof status.build_status === 'string' ? status.build_status : 'none';
        const buildError = status !== null && typeof status.build_error === 'string' ? status.build_error : '';
        const ingestBusy = this._ingestBusy();
        return html`
            <flows-base-node-editor
                .nodeId=${this.nodeId}
                .flowId=${this.flowId}
                .branchId=${this.branchId}
                .nodeConfig=${this.nodeConfig}
                .flowNodeType=${this.flowNodeType.length > 0 ? this.flowNodeType : 'code_agent'}
                .flowVariables=${this.flowVariables}
                .graphNodes=${this.graphNodes}
                .previewExecutionState=${this.previewExecutionState}
                .dataflowNode=${this.dataflowNode}
                ?embedded=${this.embedded}
            >
                <div slot="settings" class="stack">
                    <section class="section">
                        <h3 class="section-title">${this.t('code_agent_editor.hero_title')}</h3>
                        <div class="hero-card">
                            <div class="hero-row">
                                <platform-field
                                    data-testid="code-agent-source-url"
                                    pill-density="compact"
                                    mode="edit"
                                    type="string"
                                    input-type="url"
                                    .label=${this.t('code_agent_editor.source_url')}
                                    .hint=${this.t('code_agent_editor.source_url_hint')}
                                    .placeholder=${this.t('code_agent_editor.source_url_placeholder')}
                                    .value=${sourceUrl}
                                    @change=${this._onSourceUrl}
                                ></platform-field>
                                <platform-button
                                    data-testid="code-agent-import-source"
                                    density="compact"
                                    variant="primary"
                                    .loading=${this._importGitOp.busy || this._importArchiveOp.busy}
                                    @click=${() => this._onImportSource()}
                                >
                                    ${this.t('code_agent_editor.import_source')}
                                </platform-button>
                            </div>
                            <div class="or-line">${this.t('code_agent_editor.or_drop')}</div>
                            <div
                                class="dropzone"
                                data-testid="code-agent-dropzone"
                                @dragover=${this._onDragOver}
                                @drop=${this._onDrop}
                                @click=${() => this._clickHiddenInput('code-agent-file')}
                            >
                                <p class="status-line">${this.t('code_agent_editor.upload_hint')}</p>
                                <div class="dropzone-actions">
                                    <platform-button
                                        density="compact"
                                        variant="secondary"
                                        @click=${(e: Event) => { e.stopPropagation(); this._clickHiddenInput('code-agent-file'); }}
                                    >
                                        ${this.t('code_agent_editor.dropzone_files')}
                                    </platform-button>
                                    <platform-button
                                        density="compact"
                                        variant="secondary"
                                        @click=${(e: Event) => { e.stopPropagation(); this._clickHiddenInput('code-agent-folder'); }}
                                    >
                                        ${this.t('code_agent_editor.dropzone_folder')}
                                    </platform-button>
                                </div>
                                <input hidden data-testid="code-agent-file" type="file" multiple @change=${(e: Event) => this._onPickFiles(e)} @click=${(e: Event) => e.stopPropagation()} />
                                <input hidden data-testid="code-agent-folder" type="file" webkitdirectory directory multiple @change=${(e: Event) => this._onPickFiles(e)} @click=${(e: Event) => e.stopPropagation()} />
                            </div>
                            ${catalogId.length > 0 ? html`
                                <a class="open-docs" href=${this._documentsHref()} target="_blank" rel="noopener">
                                    ${this.t('code_agent_editor.open_documents')}
                                </a>
                            ` : html`<p class="status-line">${this.t('code_agent_editor.waiting_catalog')}</p>`}
                            ${ingestBusy ? html`
                                <div class="tree-loading" data-testid="code-agent-tree-loading">
                                    <platform-spinner size="xs"></platform-spinner>
                                    ${this.t('code_agent_editor.tree_loading')}
                                </div>
                            ` : this._renderTreeCollapsible()}
                        </div>
                    </section>
                    ${this._renderDetection()}
                    <section class="section">
                        <h3 class="section-title">${this.t('code_agent_editor.section_run')}</h3>
                        <platform-field
                            data-testid="code-agent-argv"
                            pill-density="compact"
                            mode="edit"
                            type="string"
                            .label=${this.t('code_agent_editor.invoke_argv')}
                            .hint=${this.t('code_agent_editor.invoke_argv_hint')}
                            .placeholder=${this.t('code_agent_editor.invoke_argv_placeholder')}
                            .value=${commandText}
                            @change=${this._onCommandText}
                        ></platform-field>
                        ${commandParsed.status === 'ok' && commandParsed.items.length > 0 ? html`
                            <p class="argv-preview" data-testid="code-agent-argv-preview">${this.t('code_agent_editor.invoke_argv_preview')}: [${commandParsed.items.map((item) => `"${item}"`).join(', ')}]</p>
                        ` : nothing}
                        <div class="row-2">
                            <platform-field
                                data-testid="code-agent-language"
                                pill-density="compact"
                                mode="edit"
                                type="enum"
                                .label=${this.t('code_agent_editor.language')}
                                .value=${language}
                                .config=${{ values: [
                                    { value: 'python', label: this.t('code_agent_editor.language_python') },
                                    { value: 'node', label: this.t('code_agent_editor.language_node') },
                                    { value: 'go', label: this.t('code_agent_editor.language_go') },
                                    { value: 'rust', label: this.t('code_agent_editor.language_rust') },
                                    { value: 'java', label: this.t('code_agent_editor.language_java') },
                                    { value: 'ruby', label: this.t('code_agent_editor.language_ruby') },
                                    { value: 'php', label: this.t('code_agent_editor.language_php') },
                                    { value: 'dotnet', label: this.t('code_agent_editor.language_dotnet') },
                                    { value: 'generic', label: this.t('code_agent_editor.language_generic') },
                                ] }}
                                @change=${this._onLanguage}
                            ></platform-field>
                            <platform-field
                                data-testid="code-agent-invoke-kind"
                                pill-density="compact"
                                mode="edit"
                                type="enum"
                                .label=${this.t('code_agent_editor.invoke_kind')}
                                .hint=${this.t('code_agent_editor.invoke_kind_hint')}
                                .value=${invokeKind}
                                .config=${{ values: [
                                    { value: 'cli', label: this.t('code_agent_editor.invoke_kind_cli') },
                                    { value: 'a2a', label: this.t('code_agent_editor.invoke_kind_a2a') },
                                ] }}
                                @change=${this._onInvokeKind}
                            ></platform-field>
                        </div>
                        ${invokeKind === 'a2a' ? html`
                            <platform-field
                                data-testid="code-agent-listen-port"
                                pill-density="compact"
                                mode="edit"
                                type="integer"
                                .label=${this.t('code_agent_editor.invoke_listen_port')}
                                .hint=${this.t('code_agent_editor.invoke_listen_port_hint')}
                                .value=${listenPort}
                                @change=${this._onListenPort}
                            ></platform-field>
                        ` : nothing}
                        <details class="glass-subtle metadata-block" data-testid="code-agent-advanced">
                            <summary>${this.t('code_agent_editor.advanced')}</summary>
                            <platform-field
                                data-testid="code-agent-source-sha"
                                pill-density="compact"
                                mode="edit"
                                type="string"
                                .label=${this.t('code_agent_editor.source_sha')}
                                .hint=${this.t('code_agent_editor.source_sha_hint')}
                                .value=${sourceSha}
                                @change=${this._onSourceSha}
                            ></platform-field>
                            <platform-field
                                data-testid="code-agent-egress"
                                pill-density="compact"
                                mode="edit"
                                type="string"
                                .label=${this.t('code_agent_editor.egress_hosts')}
                                .hint=${this.t('code_agent_editor.egress_hosts_hint')}
                                .value=${egressText}
                                @change=${this._onEgressHosts}
                            ></platform-field>
                            <platform-field
                                data-testid="code-agent-idle-ttl"
                                pill-density="compact"
                                mode="edit"
                                type="integer"
                                .label=${this.t('code_agent_editor.idle_ttl_seconds')}
                                .hint=${this.t('code_agent_editor.idle_ttl_seconds_hint')}
                                .value=${idleTtl}
                                @change=${this._onIdleTtl}
                            ></platform-field>
                            <details class="glass-subtle metadata-block" data-testid="code-agent-guest-env">
                                <summary>${this.t('code_agent_editor.guest_env')}</summary>
                                <p class="field-hint">${this.t('code_agent_editor.guest_env_hint')}</p>
                                <flows-state-mapping-editor
                                    syncKey=${`${String(this.flowId)}--${String(this.nodeId)}--guest-env`}
                                    kind="input"
                                    .allowPlatform=${true}
                                    .title=${this.t('code_agent_editor.guest_env')}
                                    .mapping=${guestEnv}
                                    .stateSuggestions=${this._stateSuggestions()}
                                    .varSuggestions=${this._varSuggestions()}
                                    .platformSuggestions=${[
                                        'OPENAI_API_KEY',
                                        'OPENAI_BASE_URL',
                                        'CAPABILITY_URL',
                                        'PLATFORM_EXECUTION_TOKEN',
                                        'PLATFORM_SESSION_ID',
                                        'PLATFORM_TASK_ID',
                                        'PLATFORM_CONTEXT_ID',
                                        'PLATFORM_FLOW_ID',
                                        'PLATFORM_NODE_ID',
                                        'PLATFORM_COMPANY_ID',
                                        'PLATFORM_USER_ID',
                                        'PLATFORM_BRANCH_ID',
                                        'PLATFORM_CHANNEL',
                                        'PLATFORM_REQUEST_ID',
                                        'PLATFORM_TRACE_ID',
                                        'PLATFORM_NAMESPACE',
                                        'PLATFORM_TEST_SCOPE',
                                    ]}
                                    @change=${this._onGuestEnvMapping}
                                ></flows-state-mapping-editor>
                            </details>
                            <details class="glass-subtle metadata-block" data-testid="code-agent-metadata">
                                <summary>${this.t('code_agent_editor.metadata')}</summary>
                                <p class="field-hint">${this.t('code_agent_editor.metadata_hint')}</p>
                                <platform-json-editor
                                    validate-json
                                    show-toolbar="false"
                                    .readonly=${false}
                                    .value=${metadataTemplateStr}
                                    @change=${(e: CustomEvent) => {
                                        if (e.detail && 'parsed' in e.detail) {
                                            this._onMetadataTemplate(e.detail.parsed);
                                        }
                                    }}
                                ></platform-json-editor>
                            </details>
                        </details>
                    </section>
                    <section class="section">
                        <h3 class="section-title">${this.t('code_agent_editor.section_image')}</h3>
                        ${this._renderStatusPanel(buildStatus, digest, buildError)}
                    </section>
                </div>
            </flows-base-node-editor>
        `;
    }
}

customElements.define('flows-code-agent-editor', FlowsCodeAgentEditor);
