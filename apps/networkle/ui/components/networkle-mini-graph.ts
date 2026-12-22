/**
 * networkle-mini-graph — компактный граф влияния (3D или mind map), один запрос influence на max depth.
 *
 * Локальные кнопки +/- глубины меняют только отображаемую глубину без повторного запроса.
 * В mindmap-режиме рядом с глубиной — блок управления масштабом превью (`compactZoom`,
 * диапазон 0.5..3): кнопки `−` / процент-с-кликом-на-сброс / `+`. Текущее значение
 * прокидывается в `<networkle-mindmap-canvas .compactZoom=${...}>`; событие `compact-zoom-change`
 * от canvas (Ctrl/⌘ + колесо) обновляет локальный state.
 *
 * `embed-chrome` — без рамки у хоста; глубина/зум компактно слева сверху, «Открыть полностью» справа сверху.
 * `show-view-mode-toggle` — переключатель mindmap/3d в оверлее; родитель слушает `view-mode-request`.
 */

import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-spinner.js';
import {
    aggregateIncidentWeightsByNode,
    computeGraphNodeDisplaySize,
    createGraphLinkLabelPlane,
    createMatteSphereNodeGroup,
    maxIncidentWeightOrOne,
    positionGraphLinkLabelMesh,
} from './graph-3d-helpers.js';
import {
    buildEntityTypeColorMapFromItems,
    buildEntityTypeIconMapFromItems,
} from '../_helpers/networkle-entity-type-visuals.js';
import { buildRelationshipTypeLabelMapFromItems } from '../_helpers/networkle-relationship-type-labels.js';
import { buildGraphWorkspaceSearch } from '../_helpers/graph-view-mode.js';
import './mindmap-canvas.js';
import type {
    CSSResultGroup,
    PropertyDeclarations,
    PropertyValues,
    TemplateResult,
} from 'lit';
import type {
    OpController,
    ResourceController,
} from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

import { cssVar } from '@platform/lib/utils/css-var.js';
const API_MAX_DEPTH = 5;
const MINI_NODE_REL_SIZE = 4;

interface GraphSceneNode extends Record<string, unknown> {
    id: string;
    name: string;
    color: string;
    level: number;
    size?: number;
    graph_weight_subtitle?: string;
    x?: number;
    y?: number;
    z?: number;
    fx?: number | undefined;
    fy?: number | undefined;
    fz?: number | undefined;
}

interface GraphSceneLink {
    source: string;
    target: string;
    directed: boolean;
    relation_type: string;
    weight: number;
}

interface GraphPoint {
    x: number;
    y: number;
    z: number;
}

interface ForceGraphCamera {
    position: { set(x: number, y: number, z: number): void };
    lookAt(x: number, y: number, z: number): void;
}

interface ForceGraphControls {
    enableRotate: boolean;
}

interface ForceGraphInstance {
    graphData(data: { nodes: GraphSceneNode[]; links: GraphSceneLink[] }): ForceGraphInstance;
    graphData(): { nodes?: GraphSceneNode[] };
    width(value: number): void;
    height(value: number): void;
    camera(): ForceGraphCamera;
    cameraPosition(): GraphPoint | null;
    controls(): ForceGraphControls | null;
    d3Force(name: string, force: () => void): void;
    _destructor?: () => void;
}

function isGraphPoint(value: unknown): value is GraphPoint {
    return isPlainRecord(value)
        && typeof value.x === 'number'
        && typeof value.y === 'number'
        && typeof value.z === 'number';
}

function firstGraphId(values: readonly unknown[]): string | null {
    for (const value of values) {
        if (typeof value === 'string' && value.trim().length > 0) {
            return value;
        }
    }
    return null;
}

export class NetworkleMiniGraph extends PlatformElement {
    static i18nNamespace = 'networkle';

    static override properties: PropertyDeclarations = {
        entityId: { type: String },
        namespace: { type: String },
        /** @type {'3d' | 'mindmap'} */
        viewMode: { type: String },
        maxDepth: { type: Number },
        initialDisplayDepth: { type: Number },
        fillContainer: { type: Boolean, reflect: true, attribute: 'fill-container' },
        /** Без рамки у хоста; embed: глубина/зум слева сверху, полный экран справа сверху. */
        embedChrome: { type: Boolean, reflect: true, attribute: 'embed-chrome' },
        /** Переключатель mindmap / 3d внутри оверлея; режим — через событие view-mode-request. */
        showViewModeToggle: { type: Boolean, reflect: true, attribute: 'show-view-mode-toggle' },
        width: { type: String },
        height: { type: String },
        _displayDepth: { state: true },
        _fitNonce: { state: true },
        _compactZoom: { state: true },
    };
    declare entityId: string;
    declare namespace: string;
    declare viewMode: string;
    declare maxDepth: number;
    declare initialDisplayDepth: number;
    declare fillContainer: boolean;
    declare embedChrome: boolean;
    declare showViewModeToggle: boolean;
    declare width: string;
    declare height: string;
    declare _displayDepth: number;
    declare _fitNonce: number;
    declare _compactZoom: number;

    static override styles: CSSResultGroup = [
        ...(PlatformElement.styles ? [PlatformElement.styles] : []),
        css`
            :host {
                display: flex;
                flex-direction: column;
                border-radius: 12px;
                overflow: hidden;
                border: 1px solid var(--glass-border-subtle);
                width: 100%;
                height: var(--mini-graph-host-height, 240px);
                min-height: 0;
                box-sizing: border-box;
            }

            :host([fill-container]) {
                flex: 1 1 0%;
                min-width: 0;
                min-height: 0;
                width: 100%;
                height: 100%;
                max-height: none;
                align-self: stretch;
            }

            :host([embed-chrome]) {
                border: none;
                border-radius: 0;
                background: transparent;
                overflow: visible;
            }

            .mini-box {
                display: flex;
                flex-direction: column;
                width: 100%;
                height: 100%;
                box-sizing: border-box;
                min-height: 0;
            }

            .mini-depth-toolbar {
                display: flex;
                align-items: center;
                justify-content: center;
                gap: var(--space-2);
                flex-shrink: 0;
                padding: var(--space-2) var(--space-3);
                border-bottom: 1px solid var(--glass-border-subtle);
                background: var(--glass-tint-subtle);
            }

            .mini-depth-label {
                font-size: var(--text-xs);
                color: var(--text-secondary);
                min-width: 7rem;
                text-align: center;
            }

            .mini-depth-btn {
                width: 32px;
                height: 32px;
                border: none;
                border-radius: var(--radius-full);
                background: var(--glass-tint-medium);
                color: var(--text-primary);
                font-size: 18px;
                line-height: 1;
                cursor: pointer;
                display: inline-flex;
                align-items: center;
                justify-content: center;
            }

            .mini-depth-btn:hover:not(:disabled) {
                background: var(--glass-tint-strong);
            }

            .mini-depth-btn:disabled {
                opacity: 0.35;
                cursor: not-allowed;
            }

            .mini-toolbar-sep {
                width: 1px;
                align-self: stretch;
                background: var(--glass-border-subtle);
                margin: 4px 4px;
            }

            .mini-zoom-label {
                font-size: var(--text-xs);
                color: var(--text-secondary);
                min-width: 3rem;
                text-align: center;
                cursor: pointer;
            }

            .mini-zoom-label:hover {
                color: var(--text-primary);
            }

            .mini-canvas-wrap {
                flex: 1 1 0%;
                min-height: 0;
                min-width: 0;
                position: relative;
            }

            .mini-canvas {
                position: absolute;
                inset: 0;
                width: 100%;
                height: 100%;
            }

            .mini-empty {
                display: flex;
                align-items: center;
                justify-content: center;
                height: 100%;
                color: var(--text-tertiary);
                font-size: 12px;
            }

            .mini-footer {
                display: flex;
                justify-content: flex-end;
                padding: var(--space-2) var(--space-3);
                border-top: 1px solid var(--glass-border-subtle);
                background: var(--glass-tint-subtle);
                flex-shrink: 0;
            }

            .mini-open-full {
                display: inline-flex;
                align-items: center;
                gap: 6px;
                padding: 6px 12px;
                border-radius: var(--radius-full);
                border: 1px solid var(--glass-border-medium);
                background: var(--glass-solid-medium);
                color: var(--text-primary);
                font-size: var(--text-xs);
                font-weight: 600;
                cursor: pointer;
            }

            .mini-open-full:hover {
                background: var(--glass-solid-strong);
            }

            .mini-box-embed {
                position: relative;
            }

            .mini-embed-floating-top {
                position: absolute;
                z-index: 2;
                top: var(--space-2);
                left: var(--space-2);
                display: flex;
                flex-direction: column;
                align-items: flex-start;
                flex-wrap: nowrap;
                gap: var(--space-1);
                max-width: min(72%, calc(100% - 7.5rem));
                pointer-events: none;
                box-sizing: border-box;
            }

            .mini-embed-floating-top > * {
                pointer-events: auto;
            }

            .mini-depth-toolbar--floating {
                border-bottom: none;
                border: 1px solid var(--glass-border-medium);
                border-radius: var(--radius-full);
                background: var(--glass-solid-medium);
                box-shadow: 0 2px 10px color-mix(in srgb, var(--text-primary) 10%, transparent);
                flex-wrap: wrap;
                max-width: 100%;
                justify-content: flex-start;
                padding: 3px 8px;
                gap: 4px;
            }

            .mini-depth-toolbar--floating .mini-depth-btn {
                width: 22px;
                height: 22px;
                font-size: 14px;
            }

            .mini-depth-toolbar--floating .mini-depth-label {
                min-width: 0;
                font-size: 10px;
                line-height: 1.2;
                max-width: 9.5rem;
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
            }

            .mini-depth-toolbar--floating .mini-toolbar-sep {
                margin: 2px 3px;
            }

            .mini-depth-toolbar--floating .mini-zoom-label {
                font-size: 10px;
                min-width: 2.25rem;
            }

            .mini-view-mode-switch {
                display: inline-flex;
                gap: 2px;
                padding: 3px 6px;
                border-radius: var(--radius-full);
                border: 1px solid var(--glass-border-medium);
                background: var(--glass-solid-medium);
                box-shadow: 0 2px 10px color-mix(in srgb, var(--text-primary) 10%, transparent);
                flex-shrink: 0;
            }

            .mini-view-mode-switch button {
                padding: 2px 8px;
                border-radius: var(--radius-full);
                border: 1px solid transparent;
                background: transparent;
                color: var(--text-secondary);
                font-size: 10px;
                font-weight: 600;
                cursor: pointer;
                white-space: nowrap;
                line-height: 1.3;
            }

            .mini-view-mode-switch button.active {
                border-color: var(--accent);
                background: var(--accent-subtle);
                color: var(--text-primary);
            }

            .mini-footer--floating {
                position: absolute;
                z-index: 2;
                top: var(--space-2);
                right: var(--space-2);
                bottom: auto;
                left: auto;
                border: none;
                padding: 0;
                background: transparent;
            }

            .mini-open-full--embed {
                padding: 4px 10px;
                gap: 4px;
                font-size: 10px;
                box-shadow: 0 2px 10px color-mix(in srgb, var(--text-primary) 10%, transparent);
            }

            .mini-open-full--embed platform-icon {
                --icon-size: 12px;
            }

            .mini-box-embed .mini-empty {
                flex: 1 1 0%;
                min-height: 120px;
            }
        `,
    ];

    private _graphOp: OpController;
    private _hasGraphRoute: SelectController<boolean>;
    private _entityTypes: ResourceController;
    private _relationshipTypes: ResourceController;
    private _graphInstance: ForceGraphInstance | null;
    private _resizeObserver: ResizeObserver | null;
    private _graphPayload: Record<string, unknown> | null;

    constructor() {
        super();
        this.entityId = '';
        this.namespace = '';
        this.viewMode = 'mindmap';
        this.maxDepth = API_MAX_DEPTH;
        this.initialDisplayDepth = 1;
        this.fillContainer = false;
        this.embedChrome = false;
        this.showViewModeToggle = false;
        this.width = '100%';
        this.height = '240px';
        this._displayDepth = 1;
        this._fitNonce = 0;
        this._compactZoom = 1;
        this._graphInstance = null;
        this._resizeObserver = null;
        this._graphOp = this.useOp('networkle/influence_graph');
        this._hasGraphRoute = this.select((state) => Array.isArray(state.router.routes)
            && state.router.routes.some((route) => isPlainRecord(route) && route.key === 'graph'));
        this._entityTypes = this.useResource('networkle/entity_types', { autoload: false });
        this._relationshipTypes = this.useResource('networkle/relationship_types');
        /** Ответ GET influence-graph только для текущего экземпляра (общий slice lastResult перетирается чужими запросами). */
        this._graphPayload = null;
    }

    private _namespace(): string {
        return typeof this.namespace === 'string' ? this.namespace.trim() : '';
    }

    _syncEntityTypesForNamespace() {
        const raw = this._namespace();
        if (raw.length === 0) {
            return;
        }
        this._entityTypes.load({ namespace: raw });
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (changed.has('embedChrome') || changed.has('showViewModeToggle')) {
            this._syncHostAriaLabel();
        }
        if (!this.hasUpdated && !this._relationshipTypes.loading && this._relationshipTypes.listTotal === null) {
            this._relationshipTypes.load(null);
        }
        if (changed.has('namespace')) {
            this._syncEntityTypesForNamespace();
        }
        if (changed.has('entityId') || changed.has('namespace')) {
            const prevRaw = changed.get('entityId');
            const prev = typeof prevRaw === 'string' ? prevRaw.trim() : '';
            const cur = this._trimEntityId();
            this._compactZoom = 1;
            if (cur.length === 0) {
                this._destroyGraphState();
            } else if (prev !== cur || changed.has('namespace')) {
                void this._loadGraph();
            }
            return;
        }
        if (changed.has('viewMode')) {
            this._teardownThreeGraph();
            this._fitNonce += 1;
            this._compactZoom = 1;
            const id = this._trimEntityId();
            if (this.viewMode === '3d' && this._graphPayload && id.length > 0) {
                void this.updateComplete.then(() =>
                    this._ensureThree().then(() => {
                        if (this._trimEntityId() === id && this.viewMode === '3d') {
                            this._initGraph();
                        }
                    }),
                );
            }
            return;
        }
        if (changed.has('_displayDepth')) {
            if (this.viewMode === 'mindmap') {
                this._fitNonce += 1;
            } else if (this._graphInstance) {
                this._syncFilteredGraphData();
            }
        }
    }

    override disconnectedCallback(): void {
        super.disconnectedCallback();
        this._destroyGraphState();
    }

    _resolveNodeColor(node: Record<string, unknown>): string {
        if (node.access === false) {
            return cssVar('--text-tertiary', 'rgba(255, 255, 255, 0.45)');
        }
        const entityType = typeof node.entity_type === 'string' ? node.entity_type.trim() : '';
        if (!entityType) {
            return cssVar('--accent-tertiary', '#8b5cf6');
        }
        const types = this._entityTypes.items;
        const match = types.find((t) => t.type_id === entityType);
        if (!match || typeof match.color !== 'string' || !match.color.trim()) {
            return cssVar('--accent-tertiary', '#8b5cf6');
        }
        return match.color.trim();
    }

    _normalizeLevel(rawNode: Record<string, unknown>, rootEntityId: string, nodeId: string): number {
        if (typeof rawNode.level === 'number' && Number.isFinite(rawNode.level)) {
            return Math.max(0, Math.floor(rawNode.level));
        }
        if (nodeId === rootEntityId) {
            return 0;
        }
        return 1;
    }

    _edgeDirected(edge: Record<string, unknown>): boolean {
        if (typeof edge.is_directed === 'boolean') {
            return edge.is_directed;
        }
        if (typeof edge.directed === 'boolean') {
            return edge.directed;
        }
        return false;
    }

    _relationshipTypeLabel(typeId: unknown): string {
        if (typeof typeId !== 'string' || typeId.trim().length === 0) {
            return 'related';
        }
        const types = this._relationshipTypes.items;
        const match = types.find((t) => t.type_id === typeId);
        if (match && typeof match.name === 'string' && match.name.trim().length > 0) {
            return match.name.trim();
        }
        return typeId;
    }

    _getFetchDepth() {
        return API_MAX_DEPTH;
    }

    _getFetchedNodes() {
        const result = this._graphPayload;
        if (!result || !Array.isArray(result.nodes)) {
            return [];
        }
        return result.nodes;
    }

    _getFetchedEdges() {
        const result = this._graphPayload;
        if (!result || !Array.isArray(result.edges)) {
            return [];
        }
        return result.edges;
    }

    _getMaxLevelInFetched() {
        const root = this._trimEntityId();
        const nodes = this._getFetchedNodes();
        if (nodes.length === 0) {
            return 0;
        }
        let maxL = 0;
        for (const raw of nodes) {
            const id = raw.entity_id || raw.id;
            if (typeof id !== 'string') {
                continue;
            }
            const level = this._normalizeLevel(raw, root, id);
            if (level > maxL) {
                maxL = level;
            }
        }
        return maxL;
    }

    _clampInitialDisplayDepth() {
        const maxL = this._getMaxLevelInFetched();
        const initial = typeof this.initialDisplayDepth === 'number' && Number.isFinite(this.initialDisplayDepth)
            ? Math.floor(this.initialDisplayDepth)
            : 1;
        let d = Math.max(1, initial);
        if (maxL > 0) {
            d = Math.min(d, maxL);
        }
        this._displayDepth = d;
    }

    _trimEntityId() {
        return typeof this.entityId === 'string' ? this.entityId.trim() : '';
    }

    _openFullWorkspace() {
        const id = this._trimEntityId();
        if (id.length === 0) {
            throw new Error('NetworkleMiniGraph: entityId required for full graph workspace');
        }
        const vm = this._resolvedViewMode();
        const search = buildGraphWorkspaceSearch({
            view: vm,
            root: id,
            depth: null,
            query: '',
        });
        // Встраивание в чужой сервис: если приложение-хозяин не знает маршрут graph
        // (mini-граф живёт вне NETWORKLE — flows и другие), SPA-навигации нет — уходим
        // полным переходом по канонической ссылке workspace, кнопка живая везде
        if (this._hasGraphRoute.value === true) {
            this.navigate('graph', {}, { search });
        } else {
            window.location.href = `/networkle/graph${search}`;
        }
    }

    _requestViewMode(next: string) {
        if (next !== 'mindmap' && next !== '3d') {
            throw new Error('NetworkleMiniGraph._requestViewMode: viewMode must be mindmap or 3d');
        }
        if (next === this._resolvedViewMode()) {
            return;
        }
        this.emit('view-mode-request', { viewMode: next });
    }

    _syncHostAriaLabel() {
        if (this.embedChrome && this.showViewModeToggle) {
            this.setAttribute('aria-label', this.t('graph.mini_graph_overlay_aria'));
        } else {
            this.removeAttribute('aria-label');
        }
    }

    _resolvedViewMode() {
        const v = this.viewMode;
        if (v === '3d' || v === 'mindmap') {
            return v;
        }
        throw new Error('NetworkleMiniGraph: viewMode must be 3d or mindmap');
    }

    /**
     * Кастомные узлы (sphere + спрайты подписей) берут THREE с window —
     * тот же инстанс, что внутри ForceGraph3D (один чанк `three` в сборке).
     * Ленивый импорт: three.js не грузится до первого открытия графа.
     */
    async _ensureThree() {
        if (typeof window === 'undefined') {
            throw new Error('NetworkleMiniGraph._ensureThree: window is not available');
        }
        if (window.THREE && typeof window.THREE.SphereGeometry === 'function' && typeof window.ForceGraph3D === 'function') {
            return;
        }
        const [mod, fg] = await Promise.all([import('three'), import('3d-force-graph')]);
        window.THREE = mod;
        window.ForceGraph3D = fg.default;
    }

    async _loadGraph() {
        const id = this._trimEntityId();
        if (id.length === 0) {
            return;
        }
        this._destroyGraphState();
        // Wire-контракт команды — snake_case как в graph workspace: entity_id + max_depth
        // верхним уровнем; namespace пробрасываем — иначе обход идёт вслепую по всем
        // пространствам компании, а embed банка памяти обязан жить внутри своего банка
        const ns = this._namespace();
        const isCurrent = () => this.isConnected && this._trimEntityId() === id && this._namespace() === ns;
        const graphResult = await this._graphOp.run({
            entity_id: id,
            max_depth: this._getFetchDepth(),
            namespace: ns.length > 0 ? ns : null,
        });
        if (!isCurrent()) {
            return;
        }
        if (!isPlainRecord(graphResult)) {
            return;
        }
        const rootId = graphResult.root_entity_id;
        if (typeof rootId !== 'string' || rootId !== id) {
            return;
        }
        const rawNodes = graphResult.nodes;
        const nodes = Array.isArray(rawNodes) ? rawNodes : [];
        if (nodes.length === 0) {
            return;
        }
        this._graphPayload = graphResult;
        this._clampInitialDisplayDepth();
        if (this._resolvedViewMode() === 'mindmap') this._fitNonce += 1;
        this.requestUpdate();
        await this.updateComplete;
        if (!isCurrent() || this.viewMode !== '3d') return;
        await this._ensureThree();
        if (isCurrent() && this.viewMode === '3d') this._initGraph();
    }

    _normalizeSceneNodes() {
        const root = this._trimEntityId();
        if (root.length === 0) {
            throw new Error('NetworkleMiniGraph._normalizeSceneNodes: entityId required');
        }
        return this._getFetchedNodes().map((raw) => {
            if (!isPlainRecord(raw)) {
                throw new Error('Graph node must be an object');
            }
            const id = firstGraphId([raw.entity_id, raw.id]);
            if (id === null) {
                throw new Error('Graph node must have entity_id or id');
            }
            const level = this._normalizeLevel(raw, root, id);
            const name = firstGraphId([raw.name, raw.label]);
            const sceneNode: GraphSceneNode = {
                id,
                name: name === null ? id : name,
                color: this._resolveNodeColor(raw),
                level,
            };
            for (const [key, value] of Object.entries(raw)) {
                if (key === 'id' || key === 'name' || key === 'color' || key === 'level') {
                    continue;
                }
                sceneNode[key] = value;
            }
            return sceneNode;
        });
    }

    _buildSceneData(displayDepth: number): { nodes: GraphSceneNode[]; links: GraphSceneLink[] } {
        const allNodes = this._normalizeSceneNodes();
        const visibleNodes = allNodes.filter((node) => node.level <= displayDepth);
        const visibleIds = new Set(visibleNodes.map((node) => node.id));

        const sceneLinks: GraphSceneLink[] = [];
        for (const edge of this._getFetchedEdges()) {
            if (!isPlainRecord(edge)) {
                continue;
            }
            const source = firstGraphId([edge.source_id, edge.source_entity_id, edge.source]);
            const target = firstGraphId([edge.target_id, edge.target_entity_id, edge.target]);
            if (source === null || target === null) {
                continue;
            }
            if (!visibleIds.has(source) || !visibleIds.has(target)) {
                continue;
            }
            const directed = this._edgeDirected(edge);
            const relationType = firstGraphId([edge.relationship_type, edge.type]);
            const edgeWeight = typeof edge.weight === 'number' && Number.isFinite(edge.weight) ? edge.weight : 1;
            sceneLinks.push({
                source,
                target,
                directed,
                relation_type: relationType === null ? 'related' : relationType,
                weight: edgeWeight,
            });
        }

        const weightByNode = aggregateIncidentWeightsByNode(sceneLinks);
        const maxW = maxIncidentWeightOrOne(weightByNode);
        const nodesWithSize = visibleNodes.map((node) => {
            const storedWeight = weightByNode.get(node.id);
            const total = storedWeight === undefined ? 0 : storedWeight;
            const rawLevel = typeof node.level === 'number' && Number.isFinite(node.level) ? node.level : 1;
            const sizingLevel = rawLevel === 0 ? 0 : 1;
            const size = computeGraphNodeDisplaySize(sizingLevel, total, maxW);
            let graphWeightSubtitle = '';
            if (total > 0) {
                const value = total.toLocaleString(undefined, { maximumFractionDigits: 2, minimumFractionDigits: 0 });
                graphWeightSubtitle = this.t('graph_page.incident_weight_subtitle', { value });
            }
            return { ...node, size, graph_weight_subtitle: graphWeightSubtitle };
        });

        return { nodes: nodesWithSize, links: sceneLinks };
    }

    _syncFilteredGraphData() {
        if (!this._graphInstance) {
            return;
        }
        const maxL = this._getMaxLevelInFetched();
        let depth = this._displayDepth;
        if (maxL > 0) {
            depth = Math.min(depth, maxL);
        }
        depth = Math.max(1, depth);
        if (depth !== this._displayDepth) {
            this._displayDepth = depth;
        }
        const { nodes, links } = this._buildSceneData(depth);
        if (nodes.length === 1) {
            const only = nodes[0];
            if (only === undefined) {
                throw new Error('networkle-mini-graph: node missing');
            }
            only.x = 0;
            only.y = 0;
            only.z = 0;
            only.fx = 0;
            only.fy = 0;
            only.fz = 0;
        }
        this._graphInstance.graphData({ nodes, links });
        requestAnimationFrame(() => {
            requestAnimationFrame(() => {
                this._applyGraphContainerSize();
            });
        });
    }

    _applyGraphContainerSize() {
        if (!this._graphInstance) {
            return;
        }
        const canvasEl = this.renderRoot?.querySelector('.mini-canvas');
        if (!canvasEl) {
            return;
        }
        const w = Math.max(1, Math.floor(canvasEl.clientWidth));
        const h = Math.max(1, Math.floor(canvasEl.clientHeight));
        this._graphInstance.width(w);
        this._graphInstance.height(h);
    }

    _initGraph() {
        const factory = window.ForceGraph3D;
        if (typeof factory !== 'function') {
            throw new Error('ForceGraph3D is not available in window');
        }
        const wrap = this.renderRoot?.querySelector('.mini-canvas-wrap');
        const container = this.renderRoot?.querySelector('.mini-canvas');
        if (!wrap || !container) {
            throw new Error('Mini graph canvas container not found');
        }
        const labelColor = cssVar('--text-primary', '#f0f4ff');
        const linkLabelColor = cssVar('--text-secondary', '#d4dae8');

        const { nodes: sceneNodes, links: sceneLinks } = this._buildSceneData(this._displayDepth);

        const linkBaseColor = cssVar('--text-tertiary', 'rgba(255, 255, 255, 0.45)');
        const linkDirectedColor = cssVar('--success', '#10b981');

        this._graphInstance = factory()(container)
            .backgroundColor('rgba(0,0,0,0)')
            .width(container.clientWidth)
            .height(container.clientHeight)
            .showNavInfo(false)
            .cooldownTicks(60)
            .warmupTicks(40)
            .nodeRelSize(MINI_NODE_REL_SIZE)
            .nodeColor((node: GraphSceneNode) => node.color)
            .nodeVal((node: GraphSceneNode) => {
                if (typeof node.size !== 'number') {
                    throw new Error('networkle-mini-graph: node size required');
                }
                return node.size;
            })
            .nodeLabel(() => '')
            .nodeThreeObject((node: GraphSceneNode) => {
                const subtitleColor = cssVar('--text-secondary', '#d4dae8');
                return createMatteSphereNodeGroup(node, {
                    nodeRelSize: MINI_NODE_REL_SIZE,
                    labelColor,
                    subtitleColor,
                    labelFontSize: 16,
                });
            })
            .nodeThreeObjectExtend(false)
            .linkColor((link: GraphSceneLink) => (link.directed ? linkDirectedColor : linkBaseColor))
            .linkWidth((link: GraphSceneLink) => (link.directed ? 0.9 : 0.6))
            .linkOpacity((link: GraphSceneLink) => (link.directed ? 0.75 : 0.45))
            .linkDirectionalArrowLength((link: GraphSceneLink) => (link.directed ? 7 : 0))
            .linkDirectionalArrowRelPos(0.88)
            .linkDirectionalArrowColor((link: GraphSceneLink) => (link.directed ? linkDirectedColor : linkBaseColor))
            .linkDirectionalParticles((link: GraphSceneLink) => (link.directed ? 2 : 0))
            .linkDirectionalParticleWidth(1.2)
            .linkDirectionalParticleSpeed(0.006)
            .linkThreeObjectExtend(true)
            .linkThreeObject((link: GraphSceneLink) => {
                const label = this._relationshipTypeLabel(link.relation_type);
                return createGraphLinkLabelPlane(label, linkLabelColor, 13, 26);
            })
            .linkPositionUpdate((mesh: unknown, coords: { start: unknown; end: unknown }) => {
                if (!isGraphPoint(coords.start) || !isGraphPoint(coords.end)) {
                    return false;
                }
                const camera = this._graphInstance !== null ? this._graphInstance.cameraPosition() : null;
                return positionGraphLinkLabelMesh(mesh, coords.start, coords.end, camera);
            })
            .enableNodeDrag(true)
            .onNodeClick((node: GraphSceneNode) => {
                this.emit('entity-open', { entityId: node.id });
            })
            .onNodeDragEnd((node: GraphSceneNode) => {
                node.fx = node.x;
                node.fy = node.y;
                node.fz = 0;
            })
            .onEngineStop(() => {
                if (!this._graphInstance) {
                    return;
                }
                this._flattenZ();
            })
            .graphData({ nodes: sceneNodes, links: sceneLinks });

        const graph = this._graphInstance;
        if (graph === null) {
            throw new Error('networkle-mini-graph: graph instance required');
        }
        graph.d3Force('flatZ', () => {
            if (this._graphInstance !== graph) {
                return;
            }
            const gd = graph.graphData();
            const nodes = gd.nodes;
            if (nodes === undefined) {
                return;
            }
            nodes.forEach((node) => { node.z = 0; node.fz = 0; });
        });

        requestAnimationFrame(() => {
            if (!this._graphInstance) {
                return;
            }
            const camera = this._graphInstance.camera();
            camera.position.set(0, 0, 280);
            camera.lookAt(0, 0, 0);
            const controls = this._graphInstance.controls();
            if (controls) {
                controls.enableRotate = false;
            }
            this._applyGraphContainerSize();
            this._setupGraphResizeObserver();
        });
    }

    _flattenZ() {
        if (!this._graphInstance) {
            return;
        }
        const gd = this._graphInstance.graphData();
        const nodes = gd.nodes;
        if (nodes === undefined) {
            return;
        }
        nodes.forEach((node) => { node.z = 0; node.fz = 0; });
    }

    _teardownGraphResizeObserver() {
        if (this._resizeObserver) {
            this._resizeObserver.disconnect();
            this._resizeObserver = null;
        }
    }

    _setupGraphResizeObserver() {
        this._teardownGraphResizeObserver();
        const wrap = this.renderRoot?.querySelector('.mini-canvas-wrap');
        if (!wrap || !this._graphInstance) {
            return;
        }
        this._resizeObserver = new ResizeObserver(() => {
            this._applyGraphContainerSize();
        });
        this._resizeObserver.observe(wrap);
    }

    _teardownThreeGraph() {
        this._teardownGraphResizeObserver();
        if (this._graphInstance) {
            this._graphInstance._destructor?.();
            this._graphInstance = null;
        }
    }

    _destroyGraphState() {
        this._graphPayload = null;
        this._teardownThreeGraph();
    }

    _onDecreaseDepth() {
        if (this._displayDepth <= 1) {
            return;
        }
        this._displayDepth -= 1;
    }

    _onIncreaseDepth() {
        const maxL = this._getMaxLevelInFetched();
        if (maxL <= 0) {
            return;
        }
        if (this._displayDepth >= maxL) {
            return;
        }
        this._displayDepth += 1;
    }

    _clampCompactZoom(value: unknown): number {
        const num = typeof value === 'number' && Number.isFinite(value) ? value : 1;
        return Math.max(0.5, Math.min(3, num));
    }

    _onCompactZoomOut() {
        const next = this._clampCompactZoom(this._compactZoom / 1.25);
        if (next === this._compactZoom) {
            return;
        }
        this._compactZoom = next;
    }

    _onCompactZoomIn() {
        const next = this._clampCompactZoom(this._compactZoom * 1.25);
        if (next === this._compactZoom) {
            return;
        }
        this._compactZoom = next;
    }

    _onCompactZoomReset() {
        if (this._compactZoom === 1) {
            return;
        }
        this._compactZoom = 1;
    }

    _onMindmapCompactZoomChange(e: CustomEvent) {
        const detail = e?.detail;
        const value = detail && typeof detail === 'object' ? detail.value : null;
        if (typeof value !== 'number' || !Number.isFinite(value)) {
            return;
        }
        this._compactZoom = this._clampCompactZoom(value);
    }

    _mindmapDisplayPayload() {
        const root = this._trimEntityId();
        const payload = this._graphPayload;
        if (!payload || root.length === 0) {
            return { nodes: [], edges: [], rootId: root };
        }
        const nodes = Array.isArray(payload.nodes) ? payload.nodes : [];
        const edges = Array.isArray(payload.edges) ? payload.edges : [];
        const depth = this._displayDepth;
        const graded = [];
        for (const raw of nodes) {
            const id = raw.entity_id || raw.id;
            if (typeof id !== 'string') {
                continue;
            }
            graded.push({
                raw,
                id,
                level: this._normalizeLevel(raw, root, id),
            });
        }
        const visibleIds = new Set(
            graded.filter((x) => x.level <= depth).map((x) => x.id),
        );
        const outNodes = graded.filter((x) => visibleIds.has(x.id)).map((x) => x.raw);
        const outEdges = edges.filter((e) => {
            const s = e.source_id || e.source_entity_id || e.source;
            const t = e.target_id || e.target_entity_id || e.target;
            return (
                typeof s === 'string'
                && typeof t === 'string'
                && visibleIds.has(s)
                && visibleIds.has(t)
            );
        });
        return { nodes: outNodes, edges: outEdges, rootId: root };
    }

    _onMindmapNodeDblClick(e: CustomEvent<{ node?: unknown }>) {
        const detail = e.detail;
        const node = isPlainRecord(detail) ? detail.node : null;
        if (!isPlainRecord(node)) {
            return;
        }
        const nodeId = node.id;
        if (typeof nodeId !== 'string' || nodeId.length === 0) {
            return;
        }
        let entityType = '';
        const payload = this._graphPayload;
        const nodes = payload && Array.isArray(payload.nodes) ? payload.nodes : [];
        const row = nodes.find((raw) => {
            const rid = raw && (raw.entity_id || raw.id);
            return typeof rid === 'string' && rid === nodeId;
        });
        if (row && typeof row.entity_type === 'string' && row.entity_type.length > 0) {
            entityType = row.entity_type;
        }
        this.emit('entity-open', { entityId: nodeId, entity_type: entityType });
    }

    override render(): TemplateResult {
        const maxL = this._getMaxLevelInFetched();
        const canDecrease = this._displayDepth > 1;
        const canIncrease = maxL > 0 && this._displayDepth < maxL;
        const fetchedNodes = this._getFetchedNodes();
        const error = this._graphOp.error;
        const entityIdTrim = this._trimEntityId();
        const vm = this._resolvedViewMode();
        const embed = this.embedChrome === true;

        if (entityIdTrim.length === 0) {
            return html`<div class="mini-box mini-empty">${this.t('graph.empty_need_entity')}</div>`;
        }

        const footerBtn = html`
            <button
                type="button"
                class=${embed ? 'mini-open-full mini-open-full--embed' : 'mini-open-full'}
                @click=${() => this._openFullWorkspace()}
            >
                <platform-icon name="fullscreen" size=${embed ? '12' : '14'}></platform-icon>
                ${this.t('graph.mini_open_full')}
            </button>
        `;

        const boxClass = embed ? 'mini-box mini-box-embed' : 'mini-box';
        const footerBar = embed
            ? html`<div class="mini-footer mini-footer--floating">${footerBtn}</div>`
            : html`<div class="mini-footer">${footerBtn}</div>`;

        if (this._graphOp.busy) {
            return html`
                <div class=${boxClass}>
                    <div class="mini-empty" style="flex:1;min-height:0;"><platform-spinner></platform-spinner></div>
                    ${footerBar}
                </div>
            `;
        }
        if (error) {
            return html`
                <div class=${boxClass}>
                    <div class="mini-empty" style="flex:1;min-height:0;">${error}</div>
                    ${footerBar}
                </div>
            `;
        }
        if (fetchedNodes.length === 0) {
            return html`
                <div class=${boxClass}>
                    <div class="mini-empty" style="flex:1;min-height:0;">${this.t('graph.mini_no_edges')}</div>
                    ${footerBar}
                </div>
            `;
        }

        const depthCap = Math.max(maxL, 1);
        const depthLabel = this.t('graph.mini_depth_level', {
            current: String(this._displayDepth),
            max: String(depthCap),
        });

        const zoomPercent = Math.round(this._compactZoom * 100);
        const canZoomOut = this._compactZoom > 0.5 + 0.001;
        const canZoomIn = this._compactZoom < 3 - 0.001;
        const zoomBlock = vm === 'mindmap'
            ? html`
                  <span class="mini-toolbar-sep" aria-hidden="true"></span>
                  <button
                      type="button"
                      class="mini-depth-btn"
                      title=${this.t('graph.mini_zoom_out')}
                      ?disabled=${!canZoomOut}
                      @click=${this._onCompactZoomOut}
                  >\u2212</button>
                  <span
                      class="mini-zoom-label"
                      title=${this.t('graph.mini_zoom_reset')}
                      @click=${this._onCompactZoomReset}
                  >${zoomPercent}%</span>
                  <button
                      type="button"
                      class="mini-depth-btn"
                      title=${this.t('graph.mini_zoom_in')}
                      ?disabled=${!canZoomIn}
                      @click=${this._onCompactZoomIn}
                  >+</button>
              `
            : nothing;

        const toolbarBody = html`
            <button
                type="button"
                class="mini-depth-btn"
                title=${this.t('graph.mini_depth_less')}
                ?disabled=${!canDecrease}
                @click=${this._onDecreaseDepth}
            >\u2212</button>
            <span class="mini-depth-label">${depthLabel}</span>
            <button
                type="button"
                class="mini-depth-btn"
                title=${this.t('graph.mini_depth_more')}
                ?disabled=${!canIncrease}
                @click=${this._onIncreaseDepth}
            >+</button>
            ${zoomBlock}
        `;

        const toolbarBlock = embed
            ? nothing
            : html`<div class="mini-depth-toolbar">${toolbarBody}</div>`;

        const viewModePill = this.showViewModeToggle
            ? html`
                <div class="mini-view-mode-switch" role="group">
                    <button
                        type="button"
                        class=${vm === 'mindmap' ? 'active' : ''}
                        @click=${() => this._requestViewMode('mindmap')}
                    >
                        ${this.t('graph.view_mode_mindmap')}
                    </button>
                    <button
                        type="button"
                        class=${vm === '3d' ? 'active' : ''}
                        @click=${() => this._requestViewMode('3d')}
                    >
                        ${this.t('graph.view_mode_3d')}
                    </button>
                </div>
            `
            : nothing;

        const floatingCluster = embed
            ? html`
                <div class="mini-embed-floating-top">
                    <div class="mini-depth-toolbar mini-depth-toolbar--floating">${toolbarBody}</div>
                    ${viewModePill}
                </div>
            `
            : nothing;

        if (vm === 'mindmap') {
            const mm = this._mindmapDisplayPayload();
            const colorMap = buildEntityTypeColorMapFromItems(this._entityTypes.items);
            const iconMap = buildEntityTypeIconMapFromItems(this._entityTypes.items);
            const colorsPlain = Object.fromEntries(colorMap);
            const iconsPlain = Object.fromEntries(iconMap);
            const relLabelsPlain = buildRelationshipTypeLabelMapFromItems(this._relationshipTypes.items);
            const showMm =
                mm.nodes.length > 0
                && typeof mm.rootId === 'string'
                && mm.rootId.length > 0;
            return html`
                <div class=${boxClass}>
                    ${toolbarBlock}
                    <div class="mini-canvas-wrap" style="min-height:180px;">
                        ${floatingCluster}
                        ${showMm
                            ? html`
                                  <networkle-mindmap-canvas
                                      compact
                                      .graphNodes=${mm.nodes}
                                      .graphEdges=${mm.edges}
                                      .rootEntityId=${mm.rootId}
                                      .entityTypeColors=${colorsPlain}
                                      .entityTypeIcons=${iconsPlain}
                                      .relationshipTypeLabels=${relLabelsPlain}
                                      defaultAccent=${cssVar('--accent', '#99A6F9')}
                                      .fitNonce=${this._fitNonce}
                                      .compactZoom=${this._compactZoom}
                                      @node-dblclick=${this._onMindmapNodeDblClick}
                                      @compact-zoom-change=${this._onMindmapCompactZoomChange}
                                  ></networkle-mindmap-canvas>
                              `
                            : html`<div class="mini-empty">${this.t('graph.empty_graph')}</div>`}
                    </div>
                    ${footerBar}
                </div>
            `;
        }

        return html`
            <div class=${boxClass}>
                ${toolbarBlock}
                <div class="mini-canvas-wrap">
                    ${floatingCluster}
                    <div class="mini-canvas"></div>
                </div>
                ${footerBar}
            </div>
        `;
    }
}

customElements.define('networkle-mini-graph', NetworkleMiniGraph);
