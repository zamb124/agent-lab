/**
 * GraphPage — экран графа знаний NETWORKLE.
 *
 * На телефоне панель инструментов и один открытый раздел занимают место над полотном.
 * На десктопе единый canvas-stage с overlay-картами:
 *   - graph-canvas (3D ForceGraph3D);
 *   - graph-search-pill (top-left): поиск + минимальная релевантность + view-mode
 *     (influence / related / path);
 *   - graph-timeline (left): фильтр диапазона created_at;
 *   - graph-toolbar (top-right): действия + переключатели панелей;
 *   - graph-legend (bottom-left): палитра entity_type + контекст;
 *   - graph-context-menu: открытие карточки, фокус, маршрут / граф от узла;
 *   - meta-pills: режим/глубина/узлы/связи.
 *
 * Все доменные данные — через фабрики платформы:
 *
 *   - useResource('networkle/entity_types')         — палитра по entity_type;
 *   - useResource('networkle/relationship_types')   — справочник типов связей;
 *   - useOp('networkle/timeline_bounds')            — границы шкалы времени;
 *   - useOp('networkle/entities_lookup')            — список сущностей и seed-нот для
 *     overview-режима;
 *   - Query `?root=<entity_id>` на маршруте `graph` — сразу корень influence,
 *     без overview-пресета (мини-превью «Открыть полностью»).
 *   - useOp('networkle/overview_graph')             — overview по списку сущностей и
 *     по результатам entitySearchOp;
 *   - useOp('networkle/influence_graph')            — influence по выбранному корню;
 *   - useOp('networkle/related_entities')           — окружение корня;
 *   - useOp('networkle/entity_relationships')       — рёбра в режиме related;
 *   - useOp('networkle/shortest_path')              — кратчайший путь;
 *   - useOp('networkle/entity_search')              — поиск по запросу.
 *
 * UI-команды (модалки, тосты, навигация) — только через helpers базы
 * (`openModal`, `toast`, `navigate`). Никаких прямых dispatch UI/ROUTER/AUTH,
 * без httpRequest, fetch, services.* / store / features.
 *
 * Живые обновления — полный набор push-событий для обоих canvas-view.
 */

import { recordRoute } from '../_helpers/entity-type-ids.js';
import { readInstantMilliseconds, utcFromMilliseconds } from '@platform/lib/utils/instant.js';
import { html, css, nothing } from 'lit';
import { GRAPH_COMPACT_WIDTH } from '../styles/networkle-shared.styles.js';
import { buttonStyles } from '@platform/lib/styles/shared/button.styles.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { selectNetworkleApiNamespace, networkleNamespaceForOptionalQuery } from '../_helpers/networkle-namespace-select.js';
import { clampTimelinePercents } from '../_helpers/networkle-timeline-range.js';
import { buildRelationshipTypeLabelMapFromItems } from '../_helpers/networkle-relationship-type-labels.js';
import {
    buildGraphWorkspaceSearch,
    parseGraphWorkspaceQuery,
} from '../_helpers/graph-view-mode.js';
import {
    buildEntityTypeColorMapFromItems,
    buildEntityTypeIconMapFromItems,
} from '../_helpers/networkle-entity-type-visuals.js';
import { CoreEvents } from '@platform/lib/events/contract.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-empty-state.js';
import './graph-canvas.js';
import './mindmap-canvas.js';
import './graph-search-pill.js';
import './graph-timeline.js';
import './graph-toolbar.js';
import './graph-legend.js';
import './graph-context-menu.js';
import type {
    CSSResultGroup,
    PropertyDeclarations,
    PropertyValues,
    TemplateResult,
} from 'lit';
import type { OpController, ResourceController, ControllerFor } from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { PlatformEvent } from '@platform/lib/events/contract.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { graphCanvasViewFromParam } from '../_helpers/graph-view-mode.js';
import type { GraphCanvasViewMode } from '../_helpers/graph-view-mode.js';
import type { NetworkleGraphUiSlice, NetworkleGraphViewSlice, GraphMobilePanel } from '../events/networkle.types.js';
import type { RouterState } from '@platform/lib/events/reducers/router.js';

import { graphColors } from './graph-colors.js';

const VIEW_MODES = ['influence', 'related', 'path'];
const PANEL_IDS = ['search', 'timeline', 'legend', 'meta'];

function eventResult(payload: unknown): Record<string, unknown> | null {
    if (!isPlainRecord(payload)) {
        throw new Error('NetworkleGraphWorkspace: event payload must be an object');
    }
    const result = payload.result;
    if (result === null || result === undefined) {
        return null;
    }
    if (!isPlainRecord(result)) {
        throw new Error('NetworkleGraphWorkspace: event result must be an object');
    }
    return result;
}

function failureMessage(payload: unknown): string {
    if (!isPlainRecord(payload) || typeof payload.message !== 'string') {
        throw new Error('NetworkleGraphWorkspace: failure message required');
    }
    return payload.message;
}
const SEARCH_DEBOUNCE_MS = 400;
const TIMELINE_RELOAD_DEBOUNCE_MS = 220;


function requireEntityId(record: Record<string, unknown>): string {
    if (typeof record.entity_id !== 'string' || record.entity_id.length === 0) {
        throw new Error('NetworkleGraphWorkspace: entity_id required');
    }
    return record.entity_id;
}

function graphText(value: unknown): string {
    return typeof value === 'string' ? value.trim() : '';
}

function firstGraphText(record: Record<string, unknown>, keys: readonly string[]): string {
    for (const key of keys) {
        const text = graphText(record[key]);
        if (text.length > 0) {
            return text;
        }
    }
    return '';
}

function _getEdgeId(edge: Record<string, unknown>): string {
    const edgeId = firstGraphText(edge, ['edge_id', 'relationship_id', 'id']);
    if (edgeId.length > 0) {
        return edgeId;
    }
    const sourceId = firstGraphText(edge, ['source_id', 'source_entity_id', 'source']);
    const targetId = firstGraphText(edge, ['target_id', 'target_entity_id', 'target']);
    if (sourceId.length === 0 || targetId.length === 0) {
        throw new Error('NetworkleGraphWorkspace: edge endpoints required');
    }
    const relationType = firstGraphText(edge, ['relationship_type', 'type']);
    return `${sourceId}:${targetId}:${relationType.length > 0 ? relationType : 'related'}`;
}

interface _MindmapCanvasEl extends Element {
    expandToNode(id: string): void;
    flyToNode(id: string): void;
}

interface _GraphCanvasEl extends Element {
    flyToNode(target: Record<string, unknown>): void;
    fitToViewport(): void;
}

type _NodeClickLike = CustomEvent | { detail: Record<string, unknown> };

export class NetworkleGraphWorkspace extends PlatformElement {
    static i18nNamespace = 'networkle';

    static override properties: PropertyDeclarations = {
        _canvasView: { state: true },
        _graphDataMode: { state: true },
        _mindmapErrorKey: { state: true },
        _rootLabelMindmap: { state: true },
        _fitNonce: { state: true },
        _highlightNodeIds: { state: true },
        _selectedRootId: { state: true },
        _maxDepth: { state: true },
        _pathSourceId: { state: true },
        _pathTargetId: { state: true },
        _pathMaxDepth: { state: true },
        _entitySearchQuery: { state: true },
        _searchMode: { state: true },
        _minScore: { state: true },
        _relationshipTypeFilter: { state: true },
        _relatedDirection: { state: true },
        _selectedNodeId: { state: true },
        _selectedEdgeId: { state: true },
        _graphPreset: { state: true },
        _labelMode: { state: true },
        _timelineStartPercent: { state: true },
        _timelineEndPercent: { state: true },
        _timelineMinTimestamp: { state: true },
        _timelineMaxTimestamp: { state: true },
        _contextMenu: { state: true },
        _graphNodes: { state: true },
        _graphEdges: { state: true },
        _shortestPathEdges: { state: true },
        _defaultOverviewActive: { state: true },
        _overviewSeedEntityIds: { state: true },
        _canvasPathState: { state: true },
        _canvasPathHint: { state: true },
        _mergeAnchorId: { state: true },
        _entitiesById: { state: true },
        /** @type {string[]} предыдущие корни графа при drill (mind map и 3D) */
        _mindmapRootStack: { state: true },
    };
    declare _canvasView: GraphCanvasViewMode;
    declare _graphDataMode: string;
    declare _mindmapErrorKey: string;
    declare _rootLabelMindmap: string;
    declare _fitNonce: number;
    declare _highlightNodeIds: string[];
    declare _selectedRootId: string;
    declare _maxDepth: number;
    declare _pathSourceId: string;
    declare _pathTargetId: string;
    declare _pathMaxDepth: number;
    declare _entitySearchQuery: string;
    declare _searchMode: string;
    declare _minScore: number;
    declare _relationshipTypeFilter: string;
    declare _relatedDirection: string;
    declare _selectedNodeId: string;
    declare _selectedEdgeId: string;
    declare _graphPreset: string;
    declare _labelMode: string;
    declare _timelineStartPercent: number;
    declare _timelineEndPercent: number;
    declare _timelineMinTimestamp: number;
    declare _timelineMaxTimestamp: number;
    declare _contextMenu: { x: number; y: number; nodeId: string; edgeId: string } | null;
    declare _graphNodes: Record<string, unknown>[];
    declare _graphEdges: Record<string, unknown>[];
    declare _shortestPathEdges: Record<string, unknown>[];
    declare _defaultOverviewActive: boolean;
    declare _overviewSeedEntityIds: string[];
    declare _canvasPathState: string;
    declare _canvasPathHint: string;
    declare _mergeAnchorId: string;
    declare _entitiesById: Map<string, Record<string, unknown>>;
    declare _mindmapRootStack: string[];

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        buttonStyles,
        css`
            :host {
                container: networkle-graph / inline-size;
                display: flex;
                flex-direction: column;
                width: 100%;
                height: 100%;
                border: none;
                border-radius: 0;
                overflow: hidden;
            }

            .header-wrap {
                flex-shrink: 0;
                padding: var(--island-page-inset) var(--island-page-inset) 0;
            }

            .canvas-stage {
                --graph-rail-inset: calc(var(--space-4) + var(--graph-rail-width));
                position: relative;
                flex: 1;
                width: 100%;
                min-height: 0;
            }

            networkle-graph-canvas,
            networkle-mindmap-canvas {
                position: absolute;
                inset: 0;
                z-index: 0;
            }

            .canvas-stage:not(.mobile) networkle-mindmap-canvas {
                inset-inline: var(--graph-rail-inset);
                width: auto;
            }

            .mindmap-overlay-title {
                max-width: min(420px, 100%);
                padding: 12px 14px;
                border-radius: 14px;
                background: var(--glass-solid-subtle);
                border: 1px solid var(--glass-border-subtle);
                backdrop-filter: blur(8px);
                pointer-events: none;
                color: var(--text-primary);
            }

            .mindmap-overlay-title h2 {
                margin: 0;
                font-size: var(--text-sm);
                font-weight: 700;
                letter-spacing: 0.02em;
            }

            .mindmap-overlay-title .root-line {
                margin-top: 6px;
                font-size: var(--text-xs);
                color: var(--text-secondary);
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }

            .mindmap-overlay-title-row {
                display: flex;
                align-items: center;
                gap: 10px;
            }

            .mindmap-overlay-title-text {
                flex: 1;
                min-width: 0;
            }

            .mindmap-back-btn {
                flex-shrink: 0;
                width: 32px;
                height: 32px;
                margin: 0;
                padding: 0;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                border: 1px solid var(--glass-border-medium);
                border-radius: var(--radius-md);
                background: var(--glass-solid-strong);
                color: var(--text-primary);
                box-shadow: var(--glass-shadow-subtle);
                cursor: pointer;
                pointer-events: auto;
            }

            .mindmap-back-btn:hover {
                border-color: var(--accent);
                background: var(--glass-solid-strong);
                color: var(--accent);
                box-shadow: var(--glass-shadow-medium);
            }

            .mindmap-back-btn:focus-visible {
                outline: var(--focus-outline);
            }

            .state-overlay {
                position: absolute;
                inset: 0;
                display: flex;
                align-items: center;
                justify-content: center;
                flex-direction: column;
                gap: var(--space-2);
                padding: var(--space-4);
                color: var(--text-secondary);
                font-size: var(--text-sm);
                text-align: center;
                z-index: 18;
                pointer-events: none;
            }

            .overlay-card {
                position: absolute;
                z-index: 12;
                color: var(--text-primary);
                pointer-events: auto;
                transition: opacity 0.18s ease;
            }

            .panel-hidden {
                display: none !important;
            }

            .top-cluster {
                position: absolute;
                z-index: 12;
                top: 20px;
                left: 20px;
                right: var(--graph-rail-inset);
                display: flex;
                flex-direction: column;
                align-items: flex-start;
                gap: 12px;
                /* Кластер прозрачен для жестов canvas в промежутках между детьми. */
                pointer-events: none;
            }

            networkle-graph-search-pill {
                max-width: 100%;
            }

            networkle-graph-timeline {
                position: absolute;
                z-index: 12;
                top: 50%;
                left: var(--space-4);
                transform: translateY(-50%);
                max-height: calc(100% - 32px);
            }

            networkle-graph-toolbar {
                position: absolute;
                top: 72px;
                right: var(--space-4);
                z-index: 14;
                --graph-toolbar-max-height-slop: 88px;
            }

            networkle-graph-legend {
                position: absolute;
                left: 16px;
                bottom: 16px;
                z-index: 12;
                max-width: 460px;
            }

            networkle-graph-context-menu {
                position: absolute;
                z-index: 20;
            }

            /* Первая строка кластера: пилюля поиска слева, статистика графа —
               прижата к правому краю на уровне режимов «Влияние/Связи/Путь»;
               при нехватке ширины переносится ниже, оставаясь у правого края. */
            .top-row {
                display: flex;
                align-items: flex-start;
                gap: 10px;
                width: 100%;
                flex-wrap: wrap;
            }

            .overlay-meta {
                margin-left: auto;
                display: flex;
                align-items: center;
                gap: 6px;
                flex-wrap: wrap;
                justify-content: flex-end;
                padding: 5px 6px 5px 10px;
                font-size: 11px;
                background: var(--glass-solid-subtle);
                border: 1px solid var(--glass-border-subtle);
                border-radius: 14px;
                backdrop-filter: blur(6px);
                pointer-events: auto;
            }

            .meta-collapse-btn {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                width: 20px;
                height: 20px;
                padding: 0;
                border: none;
                border-radius: 999px;
                background: transparent;
                color: var(--text-secondary);
                cursor: pointer;
            }

            .meta-collapse-btn:hover {
                color: var(--text-primary);
                background: var(--glass-solid-subtle);
            }

            .overlay-meta.overlay-meta-compact {
                padding: 5px 6px 5px 10px;
                flex-wrap: nowrap;
            }

            .meta-pill {
                display: inline-flex;
                align-items: center;
                padding: 4px 8px;
                border-radius: 999px;
                border: 1px solid var(--glass-border-subtle);
                background: var(--glass-solid-subtle);
                color: var(--text-secondary);
            }

            .empty-search-state,
            .empty-data-state {
                position: absolute;
                z-index: 11;
                left: 50%;
                top: 50%;
                transform: translate(-50%, -50%);
                padding: 12px 16px;
                border-radius: 12px;
                background: var(--glass-solid-medium);
                color: var(--text-primary);
                font-size: 13px;
                backdrop-filter: blur(8px);
                text-align: center;
                max-width: 80%;
            }

            .empty-data-state h3 {
                margin: 0 0 4px;
                color: var(--text-primary);
            }

            .empty-data-state p {
                margin: 0 0 12px;
                color: var(--text-secondary);
            }

            .graph-empty-import-cta {
                position: absolute;
                z-index: 10;
                left: 50%;
                bottom: 72px;
                transform: translateX(-50%);
                display: flex;
                flex-direction: column;
                align-items: center;
                gap: 8px;
                padding: 12px 16px;
                border-radius: 12px;
                border: 1px solid var(--networkle-stroke);
                background: var(--networkle-surface-muted);
                color: var(--text-secondary);
                font-size: 13px;
                max-width: min(360px, 90vw);
                text-align: center;
                backdrop-filter: blur(8px);
            }

            .graph-empty-import-cta button {
                border: 1px solid var(--accent);
                background: var(--accent);
                color: var(--text-on-accent);
                border-radius: 22px;
                padding: 8px 24px;
                font-size: 14px;
                cursor: pointer;
            }

            .loading-overlay {
                position: absolute;
                z-index: 13;
                top: 12px;
                left: 50%;
                transform: translateX(-50%);
                display: flex;
                align-items: center;
                gap: 8px;
                padding: 6px 14px;
                border-radius: 999px;
                background: var(--glass-solid-medium);
                border: 1px solid var(--glass-border-subtle);
                color: var(--text-secondary);
                font-size: 12px;
                backdrop-filter: blur(6px);
            }

            .panel-deck { display: contents; }
            .canvas-stage.mobile {
                display: flex;
                flex-direction: column;
                overflow: hidden;
                networkle-graph-canvas, networkle-mindmap-canvas {
                    position: relative;
                    order: 1;
                    flex: 1;
                    min-height: 0;
                }
                .mobile-controls {
                    display: flex;
                    flex: none;
                    align-items: center;
                    gap: var(--space-1);
                    margin: var(--space-1) var(--island-page-inset);
                    padding: var(--space-1);
                    background: var(--bg-surface);
                    border: 1px solid var(--glass-border-subtle);
                    border-radius: var(--radius-xl);
                    z-index: 14;
                }
                .mobile-controls .btn {
                    min-width: var(--platform-bottom-nav-tap-target);
                    min-height: var(--platform-bottom-nav-tap-target);
                    padding: 0;
                    border-radius: var(--radius-lg);
                    color: var(--text-secondary);
                    font-size: var(--text-sm);
                    position: relative;
                }
                .mobile-controls [data-panel="search"] {
                    flex: 1;
                    min-width: 0;
                    justify-content: start;
                    padding-inline: var(--space-2);
                    background: var(--bg-elevated);
                }
                .mobile-controls .btn[aria-expanded="true"], .mobile-controls .btn[aria-pressed="true"] {
                    background: var(--accent-subtle);
                    color: var(--accent);
                }
                .mobile-controls .filtered::after {
                    content: '';
                    position: absolute;
                    top: var(--space-2);
                    right: var(--space-2);
                    width: var(--space-2);
                    height: var(--space-2);
                    border-radius: var(--radius-full);
                    background: var(--accent);
                }
                .mobile-controls span {
                    overflow: hidden;
                    text-overflow: ellipsis;
                }
                .mobile-controls platform-icon { flex-shrink: 0; }
                .loading-overlay { top: auto; bottom: var(--space-2); pointer-events: none; }
                @container networkle-graph (max-width: 374px) {
                    .mobile-controls:has(> :nth-child(6)) { gap: 0; padding-inline: 0; }
                    .mobile-controls:has(> :nth-child(6)) [data-panel="search"] { justify-content: center; }
                    .mobile-controls:has(> :nth-child(6)) span { display: none; }
                }
                .panel-deck {
                    display: flex;
                    flex-direction: column;
                    gap: var(--space-2);
                    max-height: 54%;
                    overflow-y: auto;
                    overscroll-behavior: contain;
                    padding: var(--space-1) var(--island-page-inset);
                    z-index: 13;
                }
                .panel-deck > * { flex: none; }
                .top-cluster, networkle-graph-toolbar, networkle-graph-timeline, networkle-graph-legend {
                    position: static;
                    transform: none;
                    max-width: 100%;
                    max-height: none;
                }
                .top-cluster { align-items: stretch; gap: var(--space-2); }
                .overlay-meta { justify-content: start; margin: 0; width: 100%; }
                .meta-collapse-btn { display: none; }
                .mindmap-overlay-title { order: -1; max-width: 100%; }
                .mindmap-overlay-title h2 { display: none; }
                networkle-graph-search-pill { width: 100%; }
                .graph-empty-import-cta { bottom: var(--space-2); }
            }
        `,
    ];

    private _networkleNamespaceSel: SelectController<string | null>;
    private _routerSel: SelectController<Pick<RouterState, 'routeKey' | 'params' | 'search'>>;
    private _compact = false;
    private readonly _workspaceSize = new ResizeObserver(([entry]) => {
        if (!entry || !this.isConnected) return;
        const compact = entry.contentRect.width < GRAPH_COMPACT_WIDTH;
        if (compact === this._compact) return;
        this._compact = compact;
        this._closeMobilePanel();
        this.requestUpdate();
    });
    private _graphUi: ControllerFor<'networkle/graph_ui'>;
    private _graphView: ControllerFor<'networkle/graph_view'>;
    private _entityTypes: ResourceController;
    private _relationshipTypes: ResourceController;
    private _timelineBoundsOp: OpController;
    private _entitiesLookupOp: OpController;
    private _overviewOp: OpController;
    private _influenceOp: OpController;
    private _relatedOp: OpController;
    private _entityRelOp: OpController;
    private _shortestPathOp: OpController;
    private _entitySearchOp: OpController;
    private _personOp: OpController;

    private get _loading(): boolean {
        return this._entityTypes.loading || this._timelineBoundsOp.busy || this._entitiesLookupOp.busy
            || this._overviewOp.busy || this._influenceOp.busy || this._relatedOp.busy
            || this._entityRelOp.busy || this._shortestPathOp.busy || this._entitySearchOp.busy
            || this._personOp.busy;
    }
    private _pendingSearchFocusId: string;
    private _relatedNodesPending: Record<string, unknown>[];
    private _relatedNodeIds: Set<string>;
    private _searchDebounceTimer: ReturnType<typeof setTimeout> | null;
    private _timelineReloadTimer: ReturnType<typeof setTimeout> | null;
    private _pendingPathLookups: unknown;
    private _lastNamespaceLoaded: string | null | undefined;

    constructor() {
        super();
        this._canvasView = 'mindmap';
        this._mindmapErrorKey = '';
        this._rootLabelMindmap = '';
        this._fitNonce = 0;
        this._highlightNodeIds = [];
        this._pendingSearchFocusId = '';
        this._graphDataMode = 'influence';
        this._selectedRootId = '';
        this._maxDepth = 4;
        this._pathSourceId = '';
        this._pathTargetId = '';
        this._pathMaxDepth = 10;
        this._entitySearchQuery = '';
        this._searchMode = 'hybrid';
        this._minScore = 0.0;
        this._relationshipTypeFilter = '';
        this._relatedDirection = 'both';
        this._selectedNodeId = '';
        this._selectedEdgeId = '';
        this._graphPreset = 'readable';
        this._labelMode = 'adaptive';
        this._timelineStartPercent = 0;
        this._timelineEndPercent = 100;
        this._timelineMinTimestamp = 0;
        this._timelineMaxTimestamp = 0;
        this._contextMenu = null;
        this._graphNodes = [];
        this._relatedNodesPending = [];
        this._relatedNodeIds = new Set();
        this._graphEdges = [];
        this._shortestPathEdges = [];
        this._defaultOverviewActive = true;
        this._overviewSeedEntityIds = [];
        this._canvasPathState = 'idle';
        this._canvasPathHint = '';
        this._mergeAnchorId = '';
        this._entitiesById = new Map();
        this._searchDebounceTimer = null;
        this._timelineReloadTimer = null;
        this._mindmapRootStack = [];
        this._pendingPathLookups = null;
        this._lastNamespaceLoaded = undefined;
        this._networkleNamespaceSel = this.select(selectNetworkleApiNamespace);
        this._routerSel = this.select((state) => ({
            routeKey: state.router.routeKey,
            params: state.router.params,
            search: state.router.search,
        }));

        this._graphUi = this.useSlice('networkle/graph_ui');
        this._graphView = this.useSlice('networkle/graph_view');
        this._entityTypes = this.useResource('networkle/entity_types', { autoload: false });
        this._relationshipTypes = this.useResource('networkle/relationship_types', { autoload: true });
        this._timelineBoundsOp = this.useOp('networkle/timeline_bounds');
        this._entitiesLookupOp = this.useOp('networkle/entities_lookup');
        this._overviewOp = this.useOp('networkle/overview_graph');
        this._influenceOp = this.useOp('networkle/influence_graph');
        this._relatedOp = this.useOp('networkle/related_entities');
        this._entityRelOp = this.useOp('networkle/entity_relationships');
        this._shortestPathOp = this.useOp('networkle/shortest_path');
        this._entitySearchOp = this.useOp('networkle/entity_search');
        this._personOp = this.useOp('networkle/person_entity_self');
    }

    private get _graphUiValue(): NetworkleGraphUiSlice {
        const v = this._graphUi.value;
        if (!v) {
            throw new Error('NetworkleGraphWorkspace: graph_ui slice value missing');
        }
        return v;
    }

    private get _graphViewValue(): NetworkleGraphViewSlice {
        const v = this._graphView.value;
        if (!v) {
            throw new Error('NetworkleGraphWorkspace: graph_view slice value missing');
        }
        return v;
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this._canvasPathHint = 'graph_page.hint_browse';

        this._closeMobilePanel();
        this._compact = this.clientWidth < GRAPH_COMPACT_WIDTH;
        this._workspaceSize.observe(this);
        this.useDomEvent<KeyboardEvent>(this, 'keydown', (event) => {
            if (event.key === 'Escape' && this._graphUiValue.mobilePanel !== null) {
                this._closeMobilePanel(true);
            }
        });
        this.useEvent(CoreEvents.ROUTER_ROUTE_CHANGED, () => {
            this._onGraphRouterChanged();
        });

        this.useEvent(CoreEvents.UI_NAMESPACE_CHANGED, () => this._reloadAll());

        this.useEvent(this._timelineBoundsOp.op.events.SUCCEEDED, (event) => this._onTimelineBoundsLoaded(eventResult(event.payload)));
        this.useEvent(this._entitiesLookupOp.op.events.SUCCEEDED, (event) => this._onEntitiesLookupLoaded(eventResult(event.payload)));
        this.useEvent(this._overviewOp.op.events.SUCCEEDED, (event) => this._onGraphResponse(eventResult(event.payload)));
        this.useEvent(this._influenceOp.op.events.SUCCEEDED, (event) => this._onGraphResponse(eventResult(event.payload)));
        this.useEvent(this._relatedOp.op.events.SUCCEEDED, (event) => this._onRelatedLoaded(eventResult(event.payload)));
        this.useEvent(this._entityRelOp.op.events.SUCCEEDED, (event) => this._onEntityRelationshipsLoaded(eventResult(event.payload)));
        this.useEvent(this._shortestPathOp.op.events.SUCCEEDED, (event) => this._onShortestPathLoaded(eventResult(event.payload)));
        this.useEvent(this._entitySearchOp.op.events.SUCCEEDED, (event) => this._onSearchLoaded(eventResult(event.payload)));

        this.useEvent(this._timelineBoundsOp.op.events.FAILED, (event) => {
            this.toast('networkle:graph_page.err_timeline', { type: 'error', vars: { message: failureMessage(event.payload) } });
        });
        this.useEvent(this._shortestPathOp.op.events.FAILED, (event) => {
            this.toast('networkle:graph_page.err_path_build', { type: 'error', vars: { message: failureMessage(event.payload) } });
        });

        this._bootstrapGraphWorkspaceFromRouter();
        this._normalizeBareGraphUrl();
        this._reloadAll();
    }

    override disconnectedCallback(): void {
        this._workspaceSize.disconnect();
        if (this._searchDebounceTimer) {
            clearTimeout(this._searchDebounceTimer);
            this._searchDebounceTimer = null;
        }
        if (this._timelineReloadTimer) {
            clearTimeout(this._timelineReloadTimer);
            this._timelineReloadTimer = null;
        }
        super.disconnectedCallback();
    }

    /**
     * @param {unknown} searchRaw
     * @returns {string | null}
     */
    _readGraphRootFromSearch(searchRaw: unknown): string | null {
        const parsed = parseGraphWorkspaceQuery(typeof searchRaw === 'string' ? searchRaw : '');
        return parsed.root;
    }

    _bootstrapGraphWorkspaceFromRouter() {
        const r = this._routerSel.value;
        if (!r || typeof r.routeKey !== 'string' || r.routeKey !== 'graph') {
            return;
        }
        const rawSearch = typeof r.search === 'string' ? r.search : '';
        const parsed = parseGraphWorkspaceQuery(rawSearch);
        this._canvasView = parsed.view;
        const gv = this._graphViewValue;
        if (parsed.view !== gv.viewMode) {
            this._graphView.setViewMode({ viewMode: parsed.view });
        }
        if (parsed.depth !== null) {
            this._maxDepth = parsed.depth;
            if (parsed.depth !== gv.maxDepth) {
                this._graphView.setMaxDepth({ maxDepth: parsed.depth });
            }
        } else {
            this._maxDepth = gv.maxDepth;
        }
        const si = gv.searchInput;
        if (parsed.query.length > 0) {
            this._entitySearchQuery = parsed.query;
        } else {
            this._entitySearchQuery = si.query;
            this._searchMode = si.mode;
            this._minScore = si.minScore;
        }
        if (parsed.root !== null) {
            this._selectedRootId = parsed.root;
            this._defaultOverviewActive = false;
        }
    }

    _normalizeBareGraphUrl() {
        const r = this._routerSel.value;
        if (!r || typeof r.routeKey !== 'string' || r.routeKey !== 'graph') {
            return;
        }
        const raw = typeof r.search === 'string' ? r.search : '';
        if (raw !== '' && raw !== '?') {
            return;
        }
        const viewMode = this._graphViewValue.viewMode;
        if (viewMode !== '3d' && viewMode !== 'mindmap') {
            throw new Error('NetworkleGraphWorkspace: viewMode must be 3d or mindmap');
        }
        const gv = viewMode;
        const root =
            typeof this._selectedRootId === 'string' && this._selectedRootId.trim().length > 0
                ? this._selectedRootId.trim()
                : null;
        const s = buildGraphWorkspaceSearch({
            view: gv,
            root,
            depth: this._maxDepth,
            query: this._entitySearchQuery,
        });
        this.navigate('graph', {}, { search: s, replace: true });
    }

    _onGraphRouterChanged() {
        const r = this._routerSel.value;
        if (!r || typeof r.routeKey !== 'string' || r.routeKey !== 'graph') {
            return;
        }
        const parsed = parseGraphWorkspaceQuery(typeof r.search === 'string' ? r.search : '');
        let dirty = false;
        if (parsed.view !== this._canvasView) {
            this._canvasView = parsed.view;
            this._graphView.setViewMode({ viewMode: parsed.view });
            dirty = true;
        }
        if (parsed.depth !== null && parsed.depth !== this._maxDepth) {
            this._maxDepth = parsed.depth;
            this._graphView.setMaxDepth({ maxDepth: parsed.depth });
            dirty = true;
        }
        if (parsed.root !== null) {
            const cur =
                typeof this._selectedRootId === 'string' ? this._selectedRootId.trim() : '';
            if (parsed.root !== cur) {
                this._mindmapRootStack = [];
                this._selectedRootId = parsed.root;
                this._defaultOverviewActive = false;
                dirty = true;
            }
        }
        if (parsed.query !== this._entitySearchQuery) {
            this._entitySearchQuery = parsed.query;
            dirty = true;
        }
        if (dirty) {
            this._rebuildGraphByMode();
        }
    }

    _syncGraphLocationSearch() {
        const r = this._routerSel.value;
        if (!r || typeof r.routeKey !== 'string' || r.routeKey !== 'graph') {
            return;
        }
        const rootRaw = this._selectedRootId;
        const root =
            typeof rootRaw === 'string' && rootRaw.trim().length > 0 ? rootRaw.trim() : null;
        const s = buildGraphWorkspaceSearch({
            view: this._canvasView,
            root,
            depth: this._maxDepth,
            query: this._entitySearchQuery,
        });
        this.navigate('graph', {}, { search: s, replace: true });
    }

    /**
     * @param {unknown} graph
     * @param {string} rootId
     * @returns {string}
     */
    _rootLabelFromGraph(graph: unknown, rootId: string): string {
        const graphRecord = isPlainRecord(graph) ? graph : null;
        const nodeList = graphRecord === null ? undefined : graphRecord.nodes;
        const nodes = Array.isArray(nodeList) ? nodeList : [];
        for (const raw of nodes) {
            if (!raw || typeof raw !== 'object') {
                continue;
            }
            const idRaw = raw.entity_id !== undefined ? raw.entity_id : raw.id;
            const id = typeof idRaw === 'string' ? idRaw.trim() : '';
            if (id !== rootId) {
                continue;
            }
            const nameRaw = raw.name !== undefined ? raw.name : raw.label;
            if (typeof nameRaw === 'string' && nameRaw.trim().length > 0) {
                return nameRaw.trim();
            }
            return rootId;
        }
        return rootId;
    }

    /**
     * @returns {string}
     */
    _mindmapErrorBannerText() {
        const k = this._mindmapErrorKey;
        if (k.length === 0) {
            return '';
        }
        if (k === 'mindmap.err_person') {
            return this.t('mindmap.err_person');
        }
        if (k === 'mindmap.err_invalid_root') {
            return this.t('mindmap.err_invalid_root');
        }
        if (k === 'mindmap.err_graph') {
            return this.t('mindmap.err_graph');
        }
        if (k === 'mindmap.empty') {
            return this.t('mindmap.empty');
        }
        throw new Error('NetworkleGraphWorkspace: unknown mindmap error key');
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
    }

    _currentNamespace(): string | null {
        return this._networkleNamespaceSel.value;
    }

    _reloadAll() {
        const namespace = this._currentNamespace();
        this._lastNamespaceLoaded = namespace;
        const nq = networkleNamespaceForOptionalQuery(namespace);
        this._entityTypes.load({ namespace: nq });
        this._timelineBoundsOp.run({ namespace: nq });
    }

    _onTimelineBoundsLoaded(bounds: Record<string, unknown> | null): void {
        const minTs = readInstantMilliseconds(bounds && bounds.min_created_at);
        const maxTs = readInstantMilliseconds(bounds && bounds.max_created_at);
        const total = Number(bounds && bounds.total_entities);
        if (!Number.isFinite(total) || total <= 0 || minTs === null || maxTs === null) {
            this._timelineMinTimestamp = 0;
            this._timelineMaxTimestamp = 0;
            this._timelineStartPercent = 0;
            this._timelineEndPercent = 100;
        } else {
            this._timelineMinTimestamp = minTs;
            this._timelineMaxTimestamp = maxTs;
            this._timelineStartPercent = 0;
            this._timelineEndPercent = 100;
        }
        const namespace = this._currentNamespace();
        const timelineParams = this._getTimelineQueryParams();
        const nq = networkleNamespaceForOptionalQuery(namespace);
        const dateLeaves: Record<string, unknown>[] = [];
        if (typeof timelineParams.created_at_from === 'string') {
            dateLeaves.push({ field: 'created_at', op: '$gte', value: timelineParams.created_at_from });
        }
        if (typeof timelineParams.created_at_to === 'string') {
            dateLeaves.push({ field: 'created_at', op: '$lte', value: timelineParams.created_at_to });
        }
        const lookup: Record<string, unknown> = { namespace: nq, limit: 120 };
        if (dateLeaves.length === 1) lookup.filters = dateLeaves[0];
        else if (dateLeaves.length > 1) lookup.filters = { $and: dateLeaves };
        this._entitiesLookupOp.run(lookup);
    }

    async _onEntitiesLookupLoaded(response: Record<string, unknown> | null): Promise<void> {
        const items: Record<string, unknown>[] = response && Array.isArray(response.items) ? response.items : [];
        const map = new Map<string, Record<string, unknown>>();
        items.forEach((item: Record<string, unknown>) => {
            if (item && typeof item.entity_id === 'string') {
                map.set(item.entity_id, item);
            }
        });
        this._entitiesById = map;
        this._overviewSeedEntityIds = items
            .filter((item) => item.entity_type === 'note' && typeof item.entity_id === 'string')
            .map((item) => requireEntityId(item))
            .slice(0, 20);

        if (this._canvasView === 'mindmap') {
            this._mindmapErrorKey = '';
            let rootId = this._readGraphRootFromSearch(this._routerSel.value?.search);
            if (rootId === null) {
                const personRaw = await this._personOp.run(null);
                if (personRaw === null) {
                    this._mindmapErrorKey = 'mindmap.err_person';
                    return;
                }
                if (!isPlainRecord(personRaw)) {
                    throw new Error('NetworkleGraphWorkspace: person_entity_self invalid response');
                }
                const person = personRaw;
                const entityIdRaw = person.entity_id !== undefined ? person.entity_id : person.id;
                const entityId = typeof entityIdRaw === 'string' ? entityIdRaw.trim() : '';
                if (entityId.length === 0) {
                    throw new Error('NetworkleGraphWorkspace: person entity id missing');
                }
                rootId = entityId;
            }
            this._selectedRootId = rootId;
            this._defaultOverviewActive = false;
            this._rootLabelMindmap = rootId;
            if (!this._pathSourceId && items.length > 0) {
                this._pathSourceId = this._selectedRootId;
            }
            if (!this._pathTargetId && items.length > 1) {
                const target = items.find((entity: Record<string, unknown>) => entity.entity_id !== this._pathSourceId);
                const first = items[0];
                if (first === undefined) {
                    throw new Error('NetworkleGraphWorkspace: entity missing');
                }
                this._pathTargetId = target === undefined ? requireEntityId(first) : requireEntityId(target);
            }
            this._rebuildGraphByMode();
            return;
        }

        if (!this._selectedRootId && items.length > 0) {
            const first = items[0];
            if (first === undefined) {
                throw new Error('NetworkleGraphWorkspace: entity missing');
            }
            this._selectedRootId = requireEntityId(first);
        }
        if (!this._pathSourceId && items.length > 0) {
            this._pathSourceId = this._selectedRootId;
        }
        if (!this._pathTargetId && items.length > 1) {
            const target = items.find((entity: Record<string, unknown>) => entity.entity_id !== this._pathSourceId);
            const first = items[0];
            if (first === undefined) {
                throw new Error('NetworkleGraphWorkspace: entity missing');
            }
            this._pathTargetId = target === undefined ? requireEntityId(first) : requireEntityId(target);
        }
        this._rebuildGraphByMode();
    }

    _onGraphResponse(response: Record<string, unknown> | null): void {
        if (!response || typeof response !== 'object') {
            this._graphNodes = [];
            this._graphEdges = [];
            if (this._canvasView === 'mindmap') {
                this._mindmapErrorKey = 'mindmap.err_graph';
            }
            return;
        }
        this._graphNodes = Array.isArray(response.nodes) ? response.nodes : [];
        this._graphEdges = Array.isArray(response.edges) ? response.edges : [];
        this._shortestPathEdges = [];
        if (this._canvasView === 'mindmap') {
            const rid = typeof this._selectedRootId === 'string' ? this._selectedRootId.trim() : '';
            if (rid.length > 0) {
                this._rootLabelMindmap = this._rootLabelFromGraph(response, rid);
            }
            if (this._graphNodes.length === 0) {
                this._mindmapErrorKey = 'mindmap.empty';
            } else {
                this._mindmapErrorKey = '';
            }
        } else if (this._canvasView === '3d') {
            const rid3 = typeof this._selectedRootId === 'string' ? this._selectedRootId.trim() : '';
            if (rid3.length > 0) {
                this._rootLabelMindmap = this._rootLabelFromGraph(response, rid3);
            }
        }
        const pending = this._pendingSearchFocusId;
        if (typeof pending === 'string' && pending.length > 0) {
            this._pendingSearchFocusId = '';
            const nodeHit = this._graphNodes.some((n: Record<string, unknown>) => {
                if (!n || typeof n !== 'object') {
                    return false;
                }
                const eid = n.entity_id !== undefined ? n.entity_id : n.id;
                return typeof eid === 'string' && eid.trim() === pending;
            });
            if (nodeHit) {
                this._selectedNodeId = pending;
                this._highlightNodeIds = [pending];
                queueMicrotask(() => {
                    const mm = this.renderRoot?.querySelector('networkle-mindmap-canvas') as _MindmapCanvasEl | null;
                    if (mm && this._canvasView === 'mindmap' && typeof mm.expandToNode === 'function') {
                        mm.expandToNode(pending);
                    }
                    if (mm && this._canvasView === 'mindmap' && typeof mm.flyToNode === 'function') {
                        mm.flyToNode(pending);
                    }
                    const c = this.renderRoot?.querySelector('networkle-graph-canvas') as _GraphCanvasEl | null;
                    if (c && this._canvasView === '3d' && typeof c.flyToNode === 'function') {
                        c.flyToNode({ id: pending });
                    }
                });
            }
        }
    }

    _onRelatedLoaded(response: Record<string, unknown> | null): void {
        if (!response || typeof response !== 'object') {
            return;
        }
        const nodeMap = new Map<string, Record<string, unknown>>();
        const rootEntity = this._entitiesById.get(this._selectedRootId);
        if (rootEntity) {
            nodeMap.set(this._selectedRootId, {
                entity_id: rootEntity.entity_id,
                entity_type: rootEntity.entity_type,
                name: rootEntity.name,
                level: 0,
                access: true,
                created_at: typeof rootEntity.created_at === 'string' ? rootEntity.created_at : null,
                attributes: rootEntity.attributes && typeof rootEntity.attributes === 'object' ? rootEntity.attributes : {},
            });
        }
        (['incoming', 'outgoing', 'undirected'] as const).forEach((bucket) => {
            const collection = response[bucket];
            if (!Array.isArray(collection)) return;
            collection.forEach((node: Record<string, unknown>) => {
                if (node && typeof node.entity_id === 'string') {
                    nodeMap.set(node.entity_id, node);
                }
            });
        });
        this._relatedNodeIds = new Set(nodeMap.keys());
        this._relatedNodesPending = Array.from(nodeMap.values());
        this._entityRelOp.run({
            entity_id: this._selectedRootId,
        });
    }

    _onEntityRelationshipsLoaded(response: Record<string, unknown> | null): void {
        const relationships = response === null ? undefined : response.relationships;
        if (!Array.isArray(relationships)) {
            return;
        }
        const relationType = this._relationshipTypeFilter.trim();
        const allowed = this._relatedNodeIds;
        const filtered = relationships.filter((edge: Record<string, unknown>) => {
            const source = edge.source_entity_id;
            const target = edge.target_entity_id;
            if (typeof source !== 'string' || typeof target !== 'string') {
                return false;
            }
            if (!allowed.has(source) || !allowed.has(target)) return false;
            if (relationType.length > 0 && edge.relationship_type !== relationType) return false;
            return true;
        });
        this._graphNodes = this._relatedNodesPending;
        this._graphEdges = filtered;
        this._shortestPathEdges = [];
        const ridRel = typeof this._selectedRootId === 'string' ? this._selectedRootId.trim() : '';
        if (ridRel.length > 0 && this._canvasView === '3d') {
            this._rootLabelMindmap = this._rootLabelFromGraph({ nodes: this._graphNodes }, ridRel);
        }
    }

    _onShortestPathLoaded(response: Record<string, unknown> | null): void {
        const path = response === null ? undefined : response.path;
        const edges = response === null ? undefined : response.edges;
        if (!Array.isArray(path) || !Array.isArray(edges)) {
            return;
        }
        const undirectedPathRaw = response === null ? undefined : response.undirected_path;
        const undirectedEdgesRaw = response === null ? undefined : response.undirected_edges;
        const undirectedPath = Array.isArray(undirectedPathRaw) ? undirectedPathRaw : [];
        const undirectedEdges = Array.isArray(undirectedEdgesRaw) ? undirectedEdgesRaw : [];
        const directedExists = response !== null && response.exists === true && path.length > 0;
        const undirectedExists = response !== null && response.undirected_exists === true && undirectedPath.length > 0;
        if (!directedExists && !undirectedExists) {
            this._shortestPathEdges = [];
            this._graphNodes = [];
            this._graphEdges = [];
            this._canvasPathHint = 'graph_page.hint_route_not_found';
            this.toast('networkle:graph_page.warn_path_not_found', {
                type: 'warning',
                vars: { source: this._pathSourceId, target: this._pathTargetId },
            });
            return;
        }
        const merged = this._mergePathEdgesByKind(edges, undirectedEdges);
        this._shortestPathEdges = merged;
        const allPathNodeIds = Array.from(new Set([...path, ...undirectedPath]));
        const nodes = allPathNodeIds.map((entityId: string, index: number) => {
            const entity = this._entitiesById.get(entityId);
            if (!entity) {
                return {
                    entity_id: entityId,
                    entity_type: 'hidden',
                    name: 'Hidden',
                    level: index,
                    access: false,
                    created_at: null,
                    attributes: null,
                };
            }
            return {
                entity_id: entity.entity_id,
                entity_type: entity.entity_type,
                name: entity.name,
                level: index,
                access: true,
                created_at: typeof entity.created_at === 'string' ? entity.created_at : null,
                attributes: entity.attributes && typeof entity.attributes === 'object' ? entity.attributes : {},
            };
        });
        this._graphNodes = nodes;
        this._graphEdges = merged;
        this._canvasPathState = 'built';
        this._canvasPathHint = 'graph_page.hint_routes_dual';
    }

    _mergePathEdgesByKind(directedEdges: Record<string, unknown>[], undirectedEdges: Record<string, unknown>[]): Record<string, unknown>[] {
        const merged = new Map<string, Record<string, unknown>>();
        directedEdges.forEach((edge: Record<string, unknown>) => {
            merged.set(_getEdgeId(edge), { ...edge, path_kind: 'directed' });
        });
        undirectedEdges.forEach((edge: Record<string, unknown>) => {
            const id = _getEdgeId(edge);
            const existing = merged.get(id);
            if (!existing) {
                merged.set(id, { ...edge, path_kind: 'undirected' });
                return;
            }
            merged.set(id, { ...existing, path_kind: 'both' });
        });
        return Array.from(merged.values());
    }

    _onSearchLoaded(response: Record<string, unknown> | null): void {
        const all: Record<string, unknown>[] = response && Array.isArray(response.items) ? response.items : [];
        // Порог min score действует только для узлов с числовым score из поиска; узлы без score не трактуем как 0.
        const items = this._minScore > 0
            ? all.filter((entry: Record<string, unknown>) => {
                if (typeof entry.score !== 'number') {
                    return true;
                }
                return entry.score >= this._minScore;
            })
            : all;
        if (items.length === 0) {
            this._graphNodes = [];
            this._graphEdges = [];
            this.toast('networkle:graph.search_empty', { type: 'warning' });
            return;
        }
        const entityIds = items
            .map((entry: Record<string, unknown>) => entry.entity_id)
            .filter((id: unknown): id is string => typeof id === 'string' && id.length > 0);
        const focusId = entityIds.length > 0 ? entityIds[0] : '';
        this._pendingSearchFocusId = typeof focusId === 'string' ? focusId : '';
        const namespace = this._currentNamespace();
        const timelineParams = this._getTimelineQueryParams();
        const payload: Record<string, unknown> = {
            entity_ids: entityIds,
            max_depth: this._maxDepth,
            ...timelineParams,
        };
        if (namespace !== null) payload.namespace = namespace;
        if (this._relationshipTypeFilter.trim().length > 0) {
            payload.relationship_types = [this._relationshipTypeFilter.trim()];
        }
        this._overviewOp.run(payload);
    }

    _reloadCurrentMode() {
        this._rebuildGraphByMode();
    }

    _getTimelineQueryParams(): Record<string, string> {
        if (!this._timelineMinTimestamp || !this._timelineMaxTimestamp) return {};
        if (this._timelineStartPercent <= 0 && this._timelineEndPercent >= 100) return {};
        const span = Math.max(1, this._timelineMaxTimestamp - this._timelineMinTimestamp);
        const fromTs = this._timelineMinTimestamp + (span * (this._timelineStartPercent / 100));
        const toTs = this._timelineMinTimestamp + (span * (this._timelineEndPercent / 100));
        return {
            created_at_from: utcFromMilliseconds(Math.floor(fromTs)),
            created_at_to: utcFromMilliseconds(Math.ceil(toTs)),
        };
    }

    _rebuildGraphByMode() {
        if (this._canvasView === 'mindmap') {
            this._defaultOverviewActive = false;
        }
        if (this._entitySearchQuery.trim().length > 0) {
            this._executeSearch();
            return;
        }
        if (this._graphDataMode === 'influence' && this._defaultOverviewActive) {
            this._buildOverviewGraph();
            return;
        }
        if (!this._selectedRootId) {
            this._graphNodes = [];
            this._graphEdges = [];
            return;
        }
        if (this._graphDataMode === 'influence') {
            this._buildInfluenceGraph();
            return;
        }
        if (this._graphDataMode === 'related') {
            this._buildRelatedGraph();
            return;
        }
        if (this._graphDataMode === 'path') {
            this._buildPathGraph();
            return;
        }
    }

    _buildOverviewGraph() {
        if (this._overviewSeedEntityIds.length === 0) {
            this._graphNodes = [];
            this._graphEdges = [];
            this._shortestPathEdges = [];
            return;
        }
        const namespace = this._currentNamespace();
        const timelineParams = this._getTimelineQueryParams();
        const payload: Record<string, unknown> = {
            entity_ids: this._overviewSeedEntityIds,
            max_depth: this._maxDepth,
            ...timelineParams,
        };
        if (namespace !== null) payload.namespace = namespace;
        if (this._relationshipTypeFilter.trim().length > 0) {
            payload.relationship_types = [this._relationshipTypeFilter.trim()];
        }
        this._overviewOp.run(payload);
    }

    _buildInfluenceGraph() {
        const namespace = this._currentNamespace();
        const payload: Record<string, unknown> = {
            entity_id: this._selectedRootId,
            max_depth: this._maxDepth,
            ...this._getTimelineQueryParams(),
        };
        if (namespace !== null) payload.namespace = namespace;
        if (this._relationshipTypeFilter.trim().length > 0) {
            payload.relationship_types = [this._relationshipTypeFilter.trim()];
        }
        this._influenceOp.run(payload);
    }

    _buildRelatedGraph() {
        const payload: Record<string, unknown> = {
            entity_id: this._selectedRootId,
            direction: this._relatedDirection,
            ...this._getTimelineQueryParams(),
        };
        if (this._relationshipTypeFilter.trim().length > 0) {
            payload.relationship_type = this._relationshipTypeFilter.trim();
        }
        this._relatedOp.run(payload);
    }

    _buildPathGraph() {
        if (!this._pathSourceId || !this._pathTargetId) {
            return;
        }
        if (this._pathSourceId === this._pathTargetId) {
            this.toast('networkle:graph_page.warn_source_target_same', { type: 'warning' });
            return;
        }
        const namespace = this._currentNamespace();
        const payload: Record<string, unknown> = {
            source_entity_id: this._pathSourceId,
            target_entity_id: this._pathTargetId,
            max_depth: this._pathMaxDepth,
            ...this._getTimelineQueryParams(),
        };
        if (namespace !== null) payload.namespace = namespace;
        this._shortestPathOp.run(payload);
    }

    _executeSearch() {
        const namespace = this._currentNamespace();
        const payload: Record<string, unknown> = {
            query: this._entitySearchQuery.trim(),
            search_mode: this._searchMode,
            limit: 50,
        };
        if (namespace !== null) payload.namespace = namespace;
        this._entitySearchOp.run(payload);
    }

    _getEntityTypeColors(): Map<string, string> {
        const colors = new Map<string, string>();
        this._entityTypes.items.forEach((item) => {
            const typeId = typeof item.type_id === 'string' ? item.type_id.trim() : '';
            if (!typeId) return;
            const color = typeof item.color === 'string' ? item.color.trim() : '';
            if (color) colors.set(typeId, color);
        });
        return colors;
    }

    _getEntityTypeNames(): Map<string, string> {
        const names = new Map<string, string>();
        this._entityTypes.items.forEach((item) => {
            const typeId = typeof item.type_id === 'string' ? item.type_id.trim() : '';
            if (!typeId) return;
            const name = typeof item.name === 'string' ? item.name.trim() : '';
            if (name) names.set(typeId, name);
        });
        return names;
    }

    _getRelationshipTypeColors(): Map<string, string> {
        const colors = new Map<string, string>();
        this._relationshipTypes.items.forEach((item) => {
            const typeId = typeof item.type_id === 'string' ? item.type_id.trim() : '';
            if (!typeId) return;
            const color = typeof item.color === 'string' ? item.color.trim() : '';
            if (color) colors.set(typeId, color);
        });
        return colors;
    }

    _nodeColor(node: Record<string, unknown> | null): string {
        if (node && node.access === false) return graphColors.muted;
        const entityType = node && typeof node.entity_type === 'string' ? node.entity_type.trim() : '';
        if (!entityType) return graphColors.node;
        const colors = this._getEntityTypeColors();
        return colors.get(entityType) || graphColors.node;
    }

    _isEdgeDirected(edge: Record<string, unknown>): boolean {
        if (typeof edge.is_directed === 'boolean') return edge.is_directed;
        const relType = edge.relationship_type || edge.type;
        const relationshipType = this._relationshipTypes.items.find((item) => item.type_id === relType);
        if (!relationshipType) return true;
        return relationshipType.is_directed !== false;
    }

    _incidentWeightSubtitle(sum: unknown): string {
        if (typeof sum !== 'number' || !Number.isFinite(sum) || sum <= 0) return '';
        const value = sum.toLocaleString(undefined, { maximumFractionDigits: 2, minimumFractionDigits: 0 });
        return this.t('graph_page.incident_weight_subtitle', { value });
    }

    _onTimelineChange(event: CustomEvent) {
        const d = event.detail;
        let sp = d && typeof d.startPercent === 'number' ? d.startPercent : this._timelineStartPercent;
        let ep = d && typeof d.endPercent === 'number' ? d.endPercent : this._timelineEndPercent;
        if (this._timelineMinTimestamp > 0 && this._timelineMaxTimestamp > this._timelineMinTimestamp) {
            const c = clampTimelinePercents(sp, ep, this._timelineMinTimestamp, this._timelineMaxTimestamp);
            sp = c.startPercent;
            ep = c.endPercent;
        }
        this._timelineStartPercent = sp;
        this._timelineEndPercent = ep;
        if (this._timelineReloadTimer) clearTimeout(this._timelineReloadTimer);
        this._timelineReloadTimer = setTimeout(() => {
            this._timelineReloadTimer = null;
            this._reloadAll();
        }, TIMELINE_RELOAD_DEBOUNCE_MS);
    }

    _onSearchInput(event: CustomEvent) {
        this._entitySearchQuery = event.detail.query;
        if (this._searchDebounceTimer) clearTimeout(this._searchDebounceTimer);
        this._searchDebounceTimer = setTimeout(() => {
            this._searchDebounceTimer = null;
            this._rebuildGraphByMode();
        }, SEARCH_DEBOUNCE_MS);
    }

    _onSearchClear() {
        this._entitySearchQuery = '';
        if (this._searchDebounceTimer) {
            clearTimeout(this._searchDebounceTimer);
            this._searchDebounceTimer = null;
        }
        this._rebuildGraphByMode();
    }

    _onSearchSubmit() {
        if (this._searchDebounceTimer) {
            clearTimeout(this._searchDebounceTimer);
            this._searchDebounceTimer = null;
        }
        this._rebuildGraphByMode();
    }

    _onSearchModeChange(event: CustomEvent) {
        this._searchMode = event.detail.mode;
        if (this._entitySearchQuery.trim().length > 0) this._rebuildGraphByMode();
    }

    _onMinScoreChange(event: CustomEvent) {
        this._minScore = event.detail.minScore;
        if (this._entitySearchQuery.trim().length > 0) this._rebuildGraphByMode();
    }

    _onSearchRefresh() {
        this._reloadAll();
    }

    _onModeChange(event: CustomEvent) {
        this._graphDataMode = event.detail.mode;
        if (this._graphDataMode !== 'influence') this._defaultOverviewActive = false;
        if (this._graphDataMode !== 'path') {
            this._canvasPathState = 'idle';
            this._canvasPathHint = 'graph_page.hint_browse';
        }
        this._rebuildGraphByMode();
    }

    _onCanvasNodeClick(event: _NodeClickLike): void {
        const node = event.detail.node;
        const nativeEvent = event.detail.event;
        if (!node || typeof node.id !== 'string') return;
        this._selectedNodeId = node.id;
        if (nativeEvent?.altKey) {
            this._openEntityCard(node.id);
            return;
        }
        if (nativeEvent?.shiftKey) {
            if (!this._mergeAnchorId) {
                this._mergeAnchorId = node.id;
                this.toast('networkle:graph_page.merge_anchor_set', { type: 'info' });
                return;
            }
            if (this._mergeAnchorId === node.id) {
                this._mergeAnchorId = '';
                return;
            }
            this._openMergeModal(this._mergeAnchorId, node.id);
            this._mergeAnchorId = '';
            return;
        }
        if (this._canvasPathState === 'pick_source') {
            this._pathSourceId = node.id;
            this._pathTargetId = '';
            this._canvasPathState = 'pick_target';
            this._canvasPathHint = 'graph_page.hint_click_target';
            return;
        }
        if (this._canvasPathState === 'pick_target') {
            if (node.id === this._pathSourceId) {
                this._canvasPathHint = 'graph_page.hint_pick_other_target';
                this.toast('networkle:graph_page.warn_source_target_same', { type: 'warning' });
                return;
            }
            this._pathTargetId = node.id;
            this._canvasPathState = 'built';
            this._buildPathGraph();
            return;
        }
    }

    _onCanvasNodeDblClick(event: CustomEvent) {
        const canvas = this.renderRoot?.querySelector('networkle-graph-canvas') as _GraphCanvasEl | null;
        if (canvas && event.detail.node) canvas.flyToNode(event.detail.node);
    }

    _onCanvasLinkClick(event: CustomEvent) {
        const link = event.detail.link;
        this._selectedEdgeId = link && link.id ? link.id : '';
    }

    _onCanvasContextMenu(event: CustomEvent) {
        const node = event.detail.node;
        const rawNodeId = node === undefined || node === null ? undefined : node.id;
        const nodeId = rawNodeId === undefined || rawNodeId === null || rawNodeId === '' ? '' : String(rawNodeId);
        this._showContextMenu(event.detail.screenX, event.detail.screenY, nodeId, '');
    }

    _onCanvasClick(event: Event) {
        if (event.type === 'canvas-click' || event.target === event.currentTarget) this._closeMobilePanel();
        this._hideContextMenu();
    }

    _showContextMenu(screenX: number, screenY: number, nodeId: string, edgeId: string): void {
        const stage = this.renderRoot?.querySelector('.canvas-stage');
        if (!stage) return;
        const rect = stage.getBoundingClientRect();
        const x = Math.min(screenX - rect.left, rect.width - 180);
        const y = Math.min(screenY - rect.top, rect.height - 120);
        this._contextMenu = { x, y, nodeId, edgeId };
    }

    _hideContextMenu() {
        this._contextMenu = null;
    }

    _applyGraphFromNode(nodeId: unknown, options?: { preserveGraphDataMode?: boolean }): void {
        const preserveGraphDataMode =
            options && typeof options === 'object' && options.preserveGraphDataMode === true;
        const id = typeof nodeId === 'string' ? nodeId.trim() : '';
        if (id.length === 0) {
            throw new Error('NetworkleGraphWorkspace._applyGraphFromNode: nodeId required');
        }
        if (this._canvasView === 'mindmap' || this._canvasView === '3d') {
            const prev =
                typeof this._selectedRootId === 'string' ? this._selectedRootId.trim() : '';
            if (prev.length > 0 && prev !== id) {
                this._mindmapRootStack = [...this._mindmapRootStack, prev];
            }
        }
        this._defaultOverviewActive = false;
        this._selectedRootId = id;
        if (!preserveGraphDataMode) {
            this._graphDataMode = 'influence';
        } else if (this._graphDataMode === 'path') {
            this._graphDataMode = 'influence';
        }
        this._entitySearchQuery = '';
        if (this._searchDebounceTimer) {
            clearTimeout(this._searchDebounceTimer);
            this._searchDebounceTimer = null;
        }
        const si = this._graphViewValue.searchInput;
        this._graphView.setSearchInput({
            searchInput: {
                query: '',
                mode: si.mode,
                minScore: si.minScore,
            },
        });
        this._selectedNodeId = id;
        this._syncGraphLocationSearch();
        this._rebuildGraphByMode();
    }

    _onGraphRootBackClick() {
        if (this._canvasView !== 'mindmap' && this._canvasView !== '3d') {
            return;
        }
        if (!Array.isArray(this._mindmapRootStack) || this._mindmapRootStack.length === 0) {
            return;
        }
        const prevRoot = this._mindmapRootStack[this._mindmapRootStack.length - 1];
        if (typeof prevRoot !== 'string' || prevRoot.trim().length === 0) {
            throw new Error('NetworkleGraphWorkspace._onGraphRootBackClick: invalid stack entry');
        }
        const nextStack = this._mindmapRootStack.slice(0, -1);
        this._mindmapRootStack = nextStack;
        const trimmed = prevRoot.trim();
        this._selectedRootId = trimmed;
        this._selectedNodeId = trimmed;
        this._syncGraphLocationSearch();
        this._rebuildGraphByMode();
    }

    _onContextAction(event: CustomEvent) {
        const { action, nodeId } = event.detail;
        if (action === 'open-entity' && nodeId) {
            this._openEntityCard(nodeId);
        } else if (action === 'focus' && nodeId) {
            if (this._canvasView === 'mindmap') {
                const mm = this.renderRoot?.querySelector('networkle-mindmap-canvas') as _MindmapCanvasEl | null;
                if (mm && typeof mm.expandToNode === 'function') {
                    mm.expandToNode(nodeId);
                }
                if (mm && typeof mm.flyToNode === 'function') {
                    mm.flyToNode(nodeId);
                }
            } else {
                const canvas = this.renderRoot?.querySelector('networkle-graph-canvas') as _GraphCanvasEl | null;
                if (canvas) canvas.flyToNode({ id: nodeId });
            }
        } else if (action === 'path-from' && nodeId) {
            this._pathSourceId = nodeId;
            this._pathTargetId = '';
            this._graphDataMode = 'path';
            this._canvasPathState = 'pick_target';
            this._canvasPathHint = 'graph_page.hint_click_target';
        } else if (action === 'graph-from' && nodeId) {
            this._applyGraphFromNode(nodeId);
        }
        this._hideContextMenu();
    }

    _onMindmapNodeClick(event: CustomEvent) {
        const d = event.detail;
        const node = d && d.node;
        const nativeEvent = d && d.event;
        if (!node || typeof node.id !== 'string') {
            return;
        }
        const id = node.id.trim();
        if (id.length === 0) {
            return;
        }
        if (nativeEvent && (nativeEvent.altKey || nativeEvent.shiftKey)) {
            this._onCanvasNodeClick({ detail: { node: { id }, event: nativeEvent } });
            return;
        }
        if (this._graphDataMode === 'path'
            && (this._canvasPathState === 'pick_source' || this._canvasPathState === 'pick_target')) {
            this._onCanvasNodeClick({ detail: { node: { id }, event: nativeEvent } });
            return;
        }
        if (nativeEvent && typeof nativeEvent.detail === 'number' && nativeEvent.detail > 1) {
            return;
        }
        this._applyGraphFromNode(id, { preserveGraphDataMode: true });
    }

    _onMindmapNodeDblClick(event: CustomEvent) {
        const node = event.detail && event.detail.node;
        if (!node || typeof node.id !== 'string') {
            return;
        }
        const mm = this.renderRoot?.querySelector('networkle-mindmap-canvas') as _MindmapCanvasEl | null;
        if (mm && typeof mm.flyToNode === 'function') {
            mm.flyToNode(node.id);
        }
    }

    _onMindmapNodeContextMenu(event: CustomEvent) {
        const d = event.detail;
        const node = d && d.node;
        const id = node && typeof node.id === 'string' ? node.id : '';
        const sx = typeof d.screenX === 'number' ? d.screenX : 0;
        const sy = typeof d.screenY === 'number' ? d.screenY : 0;
        this._showContextMenu(sx, sy, id, '');
    }

    _onCanvasViewFromToolbar(event: CustomEvent) {
        this._closeMobilePanel(true);
        const d = event.detail;
        const v = d && d.canvasView;
        if (v !== '3d' && v !== 'mindmap') {
            return;
        }
        if (v === this._canvasView) {
            return;
        }
        this._canvasView = v;
        this._graphView.setViewMode({ viewMode: v });
        this._syncGraphLocationSearch();
        this._reloadAll();
    }

    _openEntityCard(entityId: string): void {
        const row = this._graphNodes.find(node => node.entity_id === entityId || node.id === entityId);
        if (row?.access === false) return;
        this.navigate(recordRoute(row?.entity_type ?? this._entitiesById.get(entityId)?.entity_type), { itemId: entityId });
    }

    _openMergeModal(entityIdA: string, entityIdB: string): void {
        this.openModal('networkle.entity_merge', { entityIdA, entityIdB });
    }

    private _fitGraph(): void {
        if (this._canvasView === 'mindmap') {
            if (this._compact) {
                this._graphUi.toggleMobileFit(null);
                return;
            }
            this._fitNonce += 1;
            return;
        }
        this.renderRoot.querySelector<_GraphCanvasEl>('networkle-graph-canvas')?.fitToViewport();
    }

    _onToolbarAction(event: CustomEvent<{ actionId: string }>) {
        const actionId = event.detail.actionId;
        if (actionId === 'fit') {
            this._fitGraph();
            return;
        }
        if (actionId !== 'depth_plus' && actionId !== 'depth_minus') this._closeMobilePanel(true);
        if (actionId === 'path_mode') {
            this._canvasPathState = 'pick_source';
            this._canvasPathHint = 'graph_page.hint_click_source';
            this._graphDataMode = 'path';
            this._entitySearchQuery = '';
            this._shortestPathEdges = [];
            this._pathSourceId = '';
            this._pathTargetId = '';
            return;
        }
        if (actionId === 'swap_path') {
            if (!this._pathSourceId || !this._pathTargetId) return;
            [this._pathSourceId, this._pathTargetId] = [this._pathTargetId, this._pathSourceId];
            this._buildPathGraph();
            return;
        }
        if (actionId === 'reset_path') {
            this._canvasPathState = 'idle';
            this._canvasPathHint = 'graph_page.hint_browse';
            this._pathSourceId = '';
            this._pathTargetId = '';
            this._shortestPathEdges = [];
            this._rebuildGraphByMode();
            return;
        }
        if (actionId === 'depth_plus') {
            const next = Math.min(5, this._maxDepth + 1);
            if (next === this._maxDepth) return;
            this._maxDepth = next;
            this._graphView.setMaxDepth({ maxDepth: next });
            this._syncGraphLocationSearch();
            this._rebuildGraphByMode();
            return;
        }
        if (actionId === 'depth_minus') {
            const next = Math.max(1, this._maxDepth - 1);
            if (next === this._maxDepth) return;
            this._maxDepth = next;
            this._graphView.setMaxDepth({ maxDepth: next });
            this._syncGraphLocationSearch();
            this._rebuildGraphByMode();
            return;
        }
        if (actionId === 'filter_rel_type') {
            const types = this._relationshipTypes.items;
            if (this._relationshipTypeFilter.trim().length > 0) {
                this._relationshipTypeFilter = '';
                this._rebuildGraphByMode();
                return;
            }
            if (types.length === 0) return;
            const selectedEdge = this._graphEdges.find((edge: Record<string, unknown>) => _getEdgeId(edge) === this._selectedEdgeId);
            const relationshipType = selectedEdge === undefined ? undefined : selectedEdge.relationship_type;
            if (typeof relationshipType === 'string' && relationshipType.length > 0) {
                this._relationshipTypeFilter = relationshipType;
            } else {
                const firstType = types[0];
                if (firstType === undefined) {
                    throw new Error('NetworkleGraphWorkspace: relationship type missing');
                }
                if (typeof firstType.type_id !== 'string' || firstType.type_id.length === 0) {
                    throw new Error('NetworkleGraphWorkspace: relationship type id required');
                }
                this._relationshipTypeFilter = firstType.type_id;
            }
            this._rebuildGraphByMode();
            return;
        }
        if (actionId === 'labels_mode') {
            this._labelMode = this._labelMode === 'adaptive' ? 'minimal' : 'adaptive';
            return;
        }
        if (actionId === 'reset_view') {
            this._mindmapRootStack = [];
            this._entitySearchQuery = '';
            this._timelineStartPercent = 0;
            this._timelineEndPercent = 100;
            this._relationshipTypeFilter = '';
            this._graphDataMode = 'influence';
            this._defaultOverviewActive = this._canvasView !== 'mindmap';
            this._canvasPathState = 'idle';
            this._canvasPathHint = 'graph_page.hint_browse';
            this._shortestPathEdges = [];
            this._reloadAll();
            return;
        }
        if (actionId === 'merge_entities') {
            if (!this._mergeAnchorId || !this._selectedNodeId) {
                this.toast('networkle:graph_page.merge_need_pair', { type: 'warning' });
                return;
            }
            if (this._mergeAnchorId === this._selectedNodeId) {
                this.toast('networkle:graph_page.merge_same_node', { type: 'warning' });
                return;
            }
            this._openMergeModal(this._mergeAnchorId, this._selectedNodeId);
            this._mergeAnchorId = '';
            return;
        }
    }

    _onMetaCollapseToggle() {
        const cur = this._graphUiValue.panels;
        const next = { ...cur, metaCollapsed: !cur.metaCollapsed };
        this._graphUi.setPanels({ panels: next });
    }

    _renderOverlayMeta(): TemplateResult | typeof nothing {
        const collapsed = !this._compact && this._graphUiValue.panels.metaCollapsed === true;
        if (collapsed) {
            return html`
                <div class="overlay-meta overlay-meta-compact">
                    <span class="meta-pill">
                        ${this.t(`graph.view_mode_${this._canvasView}`)}
                        ·
                        ${this._graphNodes.length}/${this._graphEdges.length}
                    </span>
                    <button
                        type="button"
                        class="meta-collapse-btn"
                        title=${this.t('graph_page.meta_expand')}
                        aria-label=${this.t('graph_page.meta_expand')}
                        @click=${this._onMetaCollapseToggle}
                    >
                        <platform-icon name="chevron-down" size="12"></platform-icon>
                    </button>
                </div>
            `;
        }
        return html`
            <div class="overlay-meta">
                <span class="meta-pill">${this.t('graph_page.meta_canvas')} ${this.t(`graph.view_mode_${this._canvasView}`)}</span>
                <span class="meta-pill">${this.t('graph_page.meta_mode')} ${this.t(`graph.view_mode_${this._graphDataMode}`)}</span>
                <span class="meta-pill">${this.t('graph_page.meta_depth')} ${this._maxDepth}</span>
                <span class="meta-pill">${this.t('graph_page.meta_nodes')} ${this._graphNodes.length}</span>
                <span class="meta-pill">${this.t('graph_page.meta_edges')} ${this._graphEdges.length}</span>
                <button
                    type="button"
                    class="meta-collapse-btn"
                    title=${this.t('graph_page.meta_collapse')}
                    aria-label=${this.t('graph_page.meta_collapse')}
                    @click=${this._onMetaCollapseToggle}
                >
                    <platform-icon name="chevron-up" size="12"></platform-icon>
                </button>
            </div>
        `;
    }

    _onPanelToggle(event: CustomEvent) {
        const panelId = event.detail.panelId;
        if (!PANEL_IDS.includes(panelId)) return;
        const cur = this._graphUiValue.panels;
        const next = { ...cur, [panelId]: !cur[panelId] };
        this._graphUi.setPanels({ panels: next });
    }

    private _closeMobilePanel(restoreFocus = false): void {
        const panel = this._graphUiValue.mobilePanel;
        if (panel === null) return;
        this._graphUi.setMobilePanel({ panel: null });
        if (restoreFocus) this.renderRoot.querySelector<HTMLElement>(`[data-panel="${panel}"]`)?.focus();
    }

    private _renderMobileControls(): TemplateResult {
        const current = this._graphUiValue.mobilePanel;
        const toggle = (panel: GraphMobilePanel, icon: string, label: string, filtered = false) => html`
            <button type="button" class="btn ghost ${filtered ? 'filtered' : ''}" data-panel=${panel}
                aria-label=${label} aria-expanded=${String(current === panel)} aria-controls="graph-panels"
                @click=${() => this._graphUi.setMobilePanel({ panel: current === panel ? null : panel })}>
                <platform-icon name=${icon} size="20"></platform-icon>
                ${panel === 'search' ? html`<span>${this._entitySearchQuery.trim().length > 0 ? this._entitySearchQuery : label}</span>` : nothing}
            </button>
        `;
        return html`
            <div class="mobile-controls" role="group" aria-label=${this.t('graph_page.mobile_tools')}>
                ${this._mindmapRootStack.length > 0 ? html`
                    <button type="button" class="btn ghost" aria-label=${this.t('mindmap.back_aria')} @click=${this._onGraphRootBackClick}>
                        <platform-icon name="chevron-left" size="20"></platform-icon>
                    </button>
                ` : nothing}
                ${toggle('search', 'search', this.t('graph_page.mobile_search'), this._minScore > 0)}
                ${toggle('timeline', 'calendar', this.t('graph.timeline_title'), this._timelineStartPercent > 0 || this._timelineEndPercent < 100)}
                ${toggle('info', 'info', this.t('graph_page.mobile_info'))}
                <button type="button" class="btn ghost" aria-label=${this.t('graph_page.toolbar_fit')}
                    aria-pressed=${this._canvasView === 'mindmap' ? String(this._graphUiValue.mobileFit) : nothing}
                    @click=${this._fitGraph}>
                    <platform-icon name="fullscreen" size="20"></platform-icon>
                </button>
                ${toggle('tools', 'settings', this.t('graph_page.mobile_tools'), this._relationshipTypeFilter.length > 0)}
            </div>
        `;
    }

    _onGoToImport() {
        this.navigate('namespace_imports');
    }

    override render(): TemplateResult {
        const isEmpty = this._graphNodes.length === 0;
        const isFiltered = this._timelineStartPercent > 0
            || this._timelineEndPercent < 100
            || this._entitySearchQuery.trim().length > 0
            || this._relationshipTypeFilter.trim().length > 0;
        const entityTypeColors = this._getEntityTypeColors();
        const relTypeColors = this._getRelationshipTypeColors();
        const relationshipLabelsPlain = buildRelationshipTypeLabelMapFromItems(this._relationshipTypes.items);
        const entityTypeColorsMap = buildEntityTypeColorMapFromItems(this._entityTypes.items);
        const entityTypeIconsMap = buildEntityTypeIconMapFromItems(this._entityTypes.items);
        const colorsPlain = Object.fromEntries(entityTypeColorsMap);
        const iconsPlain = Object.fromEntries(entityTypeIconsMap);

        const mobile = this._compact;
        const panel = this._graphUiValue.mobilePanel;
        const panels = mobile
            ? { search: panel === 'search', timeline: panel === 'timeline', legend: panel === 'info', meta: panel === 'info' }
            : this._graphUiValue.panels;
        const pathActions = [
            { id: 'path_mode', label: this.t('graph_page.toolbar_path_mode') },
            { id: 'swap_path', label: this.t('graph_page.toolbar_swap') },
            { id: 'reset_path', label: this.t('graph_page.toolbar_reset_path') },
        ];
        const labelsAction = { id: 'labels_mode', label: this.t('graph_page.toolbar_labels_mode') };
        const toolbarActions = [
            ...(mobile ? [] : [{ id: 'fit', label: this.t('graph_page.toolbar_fit') }]),
            ...(this._canvasView === '3d' ? pathActions : []),
            { id: 'depth_plus', label: this.t('graph_page.toolbar_depth_plus') },
            { id: 'depth_minus', label: this.t('graph_page.toolbar_depth_minus') },
            { id: 'filter_rel_type', label: this.t('graph_page.toolbar_filter_rel_type') },
            ...(this._canvasView === '3d' ? [labelsAction] : []),
            { id: 'reset_view', label: this.t('graph_page.toolbar_reset_view') },
            { id: 'merge_entities', label: this.t('graph_page.toolbar_merge') },
        ];
        const toolbarToggles = mobile ? [] : [
            { id: 'search', label: this.t('graph_page.panel_toggle_search'), active: this._graphUiValue.panels.search },
            { id: 'timeline', label: this.t('graph_page.panel_toggle_timeline'), active: this._graphUiValue.panels.timeline },
            { id: 'legend', label: this.t('graph_page.panel_toggle_legend'), active: this._graphUiValue.panels.legend },
            { id: 'meta', label: this.t('graph_page.panel_toggle_meta'), active: this._graphUiValue.panels.meta },
        ];

        const rid = typeof this._selectedRootId === 'string' ? this._selectedRootId.trim() : '';
        const showMindmapCanvas =
            this._canvasView === 'mindmap'
            && this._mindmapErrorKey.length === 0
            && this._graphNodes.length > 0
            && rid.length > 0;

        return html`
            <div class="header-wrap">
                <page-header title=${this.t('routes.graph')}></page-header>
            </div>
            <div class="canvas-stage ${mobile ? 'mobile' : ''}" @click=${this._onCanvasClick}>
                ${this._canvasView === '3d'
                    ? html`
                          <networkle-graph-canvas
                              .graphNodes=${this._graphNodes}
                              .graphEdges=${this._graphEdges}
                              .shortestPathEdges=${this._shortestPathEdges}
                              .graphPreset=${this._graphPreset}
                              .labelMode=${this._labelMode}
                              .selectedNodeId=${this._selectedNodeId}
                              .selectedEdgeId=${this._selectedEdgeId}
                              .pathSourceId=${this._pathSourceId}
                              .pathTargetId=${this._pathTargetId}
                              .nodeColorFn=${(node: Record<string, unknown>) => this._nodeColor(node)}
                              .edgeDirectedFn=${(edge: Record<string, unknown>) => this._isEdgeDirected(edge)}
                              .relationshipTypeColors=${relTypeColors}
                              .relationshipTypeLabels=${relationshipLabelsPlain}
                              .incidentWeightSubtitleFn=${(sum: unknown) => this._incidentWeightSubtitle(sum)}
                              @node-click=${this._onCanvasNodeClick}
                              @node-dblclick=${this._onCanvasNodeDblClick}
                              @node-contextmenu=${this._onCanvasContextMenu}
                              @link-click=${this._onCanvasLinkClick}
                              @canvas-click=${this._onCanvasClick}
                          ></networkle-graph-canvas>
                      `
                    : nothing}
                ${this._canvasView === 'mindmap' && showMindmapCanvas
                    ? html`
                          <networkle-mindmap-canvas
                              .graphNodes=${this._graphNodes}
                              .graphEdges=${this._graphEdges}
                              .rootEntityId=${rid}
                              .entityTypeColors=${colorsPlain}
                              .entityTypeIcons=${iconsPlain}
                              .relationshipTypeLabels=${relationshipLabelsPlain}
                              .portrait=${mobile}
                              .fitAll=${this._graphUiValue.mobileFit}
                              .fitNonce=${this._fitNonce}
                              .selectedNodeId=${this._selectedNodeId}
                              .highlightNodeIds=${this._highlightNodeIds}
                              @ctx-action=${this._onContextAction}
                              @node-click=${this._onMindmapNodeClick}
                              @node-dblclick=${this._onMindmapNodeDblClick}
                              @node-contextmenu=${this._onMindmapNodeContextMenu}
                              @link-click=${this._onCanvasLinkClick}
                              @canvas-click=${this._onCanvasClick}
                          ></networkle-mindmap-canvas>
                      `
                    : nothing}

                ${mobile ? this._renderMobileControls() : nothing}
                <div id="graph-panels" class="panel-deck ${mobile && panel === null ? 'panel-hidden' : ''}">
                    ${!mobile || panels.search || panels.meta ? html`<div class="top-cluster">
                        <div class="top-row">
                            <networkle-graph-search-pill
                                class=${panels.search ? '' : 'panel-hidden'}
                                .query=${this._entitySearchQuery}
                                .viewMode=${this._graphDataMode}
                                .modes=${VIEW_MODES}
                                .searchMode=${this._searchMode}
                                .minScore=${this._minScore}
                                @search-input=${this._onSearchInput}
                                @search-clear=${this._onSearchClear}
                                @search-submit=${this._onSearchSubmit}
                                @search-mode-change=${this._onSearchModeChange}
                                @min-score-change=${this._onMinScoreChange}
                                @mode-change=${this._onModeChange}
                                @refresh=${this._onSearchRefresh}
                            ></networkle-graph-search-pill>

                            ${panels.meta ? this._renderOverlayMeta() : nothing}
                        </div>

                        ${!mobile || panels.meta
                            ? html`
                                  <div class="mindmap-overlay-title">
                                      <div class="mindmap-overlay-title-row">
                                          ${!mobile && this._mindmapRootStack.length > 0
                                              ? html`
                                                    <button
                                                        type="button"
                                                        class="mindmap-back-btn"
                                                        title=${this.t('mindmap.back')}
                                                        aria-label=${this.t('mindmap.back_aria')}
                                                        @click=${this._onGraphRootBackClick}
                                                    >
                                                        <platform-icon name="chevron-left" size="20"></platform-icon>
                                                    </button>
                                                `
                                              : nothing}
                                          <div class="mindmap-overlay-title-text">
                                              <h2>
                                                  ${this._canvasView === 'mindmap'
                                                      ? this.t('mindmap.overlay_title')
                                                      : this.t('graph.view_mode_3d')}
                                              </h2>
                                              <div class="root-line">${this._rootLabelMindmap}</div>
                                          </div>
                                      </div>
                                  </div>
                              `
                            : nothing}

                    </div>` : nothing}

                    ${panels.timeline ? html`
                        <networkle-graph-timeline
                            .minTimestamp=${this._timelineMinTimestamp}
                            .maxTimestamp=${this._timelineMaxTimestamp}
                            .startPercent=${this._timelineStartPercent}
                            .endPercent=${this._timelineEndPercent}
                            @timeline-change=${this._onTimelineChange}
                        ></networkle-graph-timeline>
                    ` : nothing}

                    ${!mobile || panel === 'tools' ? html`<networkle-graph-toolbar
                        .actions=${toolbarActions}
                        .toggles=${toolbarToggles}
                        .labelMode=${this._labelMode}
                        .canvasView=${this._canvasView}
                        @view-mode-change=${this._onCanvasViewFromToolbar}
                        @toolbar-action=${this._onToolbarAction}
                        @panel-toggle=${this._onPanelToggle}
                    ></networkle-graph-toolbar>` : nothing}

                    ${panels.legend ? html`
                        <networkle-graph-legend
                            .nodes=${this._graphNodes}
                            .entityTypeColors=${entityTypeColors}
                            .entityTypeNames=${this._getEntityTypeNames()}
                            .canvasHint=${this._canvasView === 'mindmap' ? this.t('mindmap.overlay_title') : (this._canvasPathHint ? this.t(this._canvasPathHint) : '')}
                            .selectedNodeId=${this._selectedNodeId}
                            .selectedEdgeId=${this._selectedEdgeId}
                        ></networkle-graph-legend>
                    ` : nothing}

                </div>

                ${this._loading ? html`
                    <div class="loading-overlay">
                        <platform-spinner size="xs"></platform-spinner>
                    </div>
                ` : nothing}

                ${this._canvasView === 'mindmap' && !this._loading && this._mindmapErrorKey.length > 0 ? html`
                    <div class="state-overlay">
                        <platform-icon name="alert" size="32"></platform-icon>
                        <span>${this._mindmapErrorBannerText()}</span>
                    </div>
                ` : nothing}

                ${isEmpty && isFiltered ? html`
                    <platform-empty-state icon="search" title=${this.t('graph_page.empty_search')}></platform-empty-state>
                ` : nothing}

                ${isEmpty && !isFiltered && !this._loading && this._canvasView === '3d' ? html`
                    <platform-empty-state icon="import" title=${this.t('graph_page.empty_import_hint')}>
                        <button type="button" @click=${this._onGoToImport}>
                            ${this.t('graph_page.empty_import_cta')}
                        </button>
                    </platform-empty-state>
                ` : nothing}

                <networkle-graph-context-menu
                    .x=${this._contextMenu ? this._contextMenu.x : 0}
                    .y=${this._contextMenu ? this._contextMenu.y : 0}
                    .nodeId=${this._contextMenu ? this._contextMenu.nodeId : ''}
                    .edgeId=${this._contextMenu ? this._contextMenu.edgeId : ''}
                    .visible=${this._contextMenu !== null}
                    @ctx-action=${this._onContextAction}
                ></networkle-graph-context-menu>
            </div>
        `;
    }
}

customElements.define('networkle-graph-workspace', NetworkleGraphWorkspace);
