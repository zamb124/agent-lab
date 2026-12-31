/**
 * EntitiesPage — основной экран сущностей NETWORKLE.
 *
 * На десктопе карточка открывается поверх списка, на мобильном — отдельной вкладкой.
 *
 *   - useCursorList('networkle/entities_list')   — лента сущностей с фильтрами
 *     namespace / type / subtype / status / tags / date range / search.
 *   - useResource('networkle/entity_types')      — типы для чипсов и иконок.
 *   - useOp('networkle/entity_bulk_delete')      — массовое удаление.
 *   - useOp('networkle/entity_bulk_update')      — массовая смена статуса.
 *
 * UI-команды (модалки, тосты, навигация) — только через helpers базы
 * (`openModal`, `toast`, `navigate`). Никаких прямых dispatch UI/ROUTER/AUTH,
 * httpRequest, fetch, services.* / store / features.
 *
 * Живые обновления:
 *   - смена пространства сбрасывает выделение, запрашивает типы и ленту.
 *   - cursor list / resource factories; domain `networkle/entity/*` — durable bus
 *     (delivery=None), не UI push: список обновляется после локальных мутаций.
 */

import { recordRoute } from '../_helpers/entity-type-ids.js';
import '@platform/lib/components/platform-price-chip.js';
import { ENTITY_RETRIEVAL_STAGES, SEARCH_MODES } from '../_helpers/entity-query.js';
import '@platform/lib/components/platform-modal-search-field.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-segmented-control.js';
import { PlatformFilterBar } from '@platform/lib/components/platform-filter-bar.js';
import { surfaceActionStyles } from '@platform/lib/styles/shared/button.styles.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-menu.js';
import type { PlatformMenu, PlatformMenuItem } from '@platform/lib/components/platform-menu.js';
import '@platform/lib/components/platform-popover.js';
import { networklePageHeaderStyles, scoreBadge, scoreBar } from '../styles/networkle-shared.styles.js';
import { html, css, nothing } from 'lit';
import { repeat } from 'lit/directives/repeat.js';
import { styleMap } from 'lit/directives/style-map.js';
import { ENTITY_STATUS_VALUES } from '../_helpers/entity-status.js';
import { searchScorePercent } from '../_helpers/search-score-percent.js';
import { NetworkleNamespacePage } from './networkle-namespace-page.js';
import { networkleNamespaceForOptionalQuery } from '../_helpers/networkle-namespace-select.js';
import { CoreEvents } from '@platform/lib/events/contract.js';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-date-picker.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/platform-empty-state.js';
import '@platform/lib/components/layout/page-header.js';
import { renderWorkItemLink } from '@platform/lib/components/platform-work-item-badge.js';
import { trackModalLayer } from '@platform/lib/utils/modal-z-stack.js';
import { formatPlatformDate } from '@platform/lib/utils/format-platform-date.js';
import { isCalendarDay } from '@platform/lib/utils/instant.js';
import { openNetworkleLaraAssistant } from '../_helpers/open-networkle-lara-assistant.js';
import { readNetworkleListViewMode, writeNetworkleListViewMode } from '../_helpers/networkle-list-view-mode-preference.js';
import '../pages/entity-detail-page.js';
import type { NetworkleEntityDetailPage } from './entity-detail-page.js';
import '../components/networkle-reflect-ask.js';
import type {
    CSSResultGroup,
    PropertyDeclarations,
    PropertyValues,
    TemplateResult,
} from 'lit';
import type {
    ControllerFor,
    ResourceController,
} from '@platform/lib/base/use-resource.js';
import type { EntityResponse } from '@platform/lib/events/wire/networkle.gen.js';
import type { AuthUser } from '@platform/lib/events/reducers/auth.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

const MERGE_DRAG_MIME = 'application/x-networkle-entity-merge';
const STATUS_FILTERS = ['active', 'archived'];

function requireEntityId(row: EntityResponse): string {
    if (typeof row.entity_id !== 'string' || row.entity_id.length === 0) {
        throw new Error('entities-page: entity_id required');
    }
    return row.entity_id;
}

function requireTypeId(row: Record<string, unknown>): string {
    if (typeof row.type_id !== 'string' || row.type_id.length === 0) {
        throw new Error('entities-page: entity type id required');
    }
    return row.type_id;
}

function typeLabel(row: Record<string, unknown>): string {
    if (typeof row.name === 'string' && row.name.length > 0) return row.name;
    return requireTypeId(row);
}

function _compareEntityTypesByLabel(a: Record<string, unknown>, b: Record<string, unknown>): number {
    return typeLabel(a).localeCompare(typeLabel(b), undefined, { sensitivity: 'base' });
}

function _sortedEntityTypesForChips(items: unknown): Record<string, unknown>[] {
    if (!Array.isArray(items)) return [];
    const list: Record<string, unknown>[] = [];
    for (const item of items) {
        if (!isPlainRecord(item)) continue;
        const typeId = item.type_id;
        if (typeof typeId !== 'string' || typeId.length === 0) continue;
        list.push(item);
    }
    const sorted = [...list];
    sorted.sort(_compareEntityTypesByLabel);
    const seen = new Set<string>();
    return sorted.filter((row) => {
        const listType = row.list_entity_type;
        const listSubtype = row.list_entity_subtype;
        const key = `${typeof listType === 'string' ? listType : requireTypeId(row)}${typeof listSubtype === 'string' ? listSubtype : ''}`;
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
    });
}

function _entityTypeChipGroups(items: unknown): { root: Record<string, unknown>; members: Record<string, unknown>[] }[] {
    const sorted = _sortedEntityTypesForChips(items);
    if (sorted.length === 0) return [];
    const inSet = new Set<string>(sorted.map((row) => requireTypeId(row)));
    const roots: Record<string, unknown>[] = [];
    for (const t of sorted) {
        const p = typeof t.parent_type_id === 'string' ? t.parent_type_id : '';
        if (p.length === 0 || !inSet.has(p)) {
            roots.push(t);
        }
    }
    roots.sort(_compareEntityTypesByLabel);

    function collectDescendants(parentId: string): Record<string, unknown>[] {
        const direct = sorted.filter((row) => row.parent_type_id === parentId);
        direct.sort(_compareEntityTypesByLabel);
        const out: Record<string, unknown>[] = [];
        for (const c of direct) {
            out.push(c);
            out.push(...collectDescendants(requireTypeId(c)));
        }
        return out;
    }

    return roots.map((root) => ({
        root,
        members: [root, ...collectDescendants(requireTypeId(root))],
    }));
}

export class NetworkleEntitiesPage extends NetworkleNamespacePage {
    static i18nNamespace = 'networkle';

    static override properties: PropertyDeclarations = {
        _query: { state: true },
        _searchMode: { state: true },
        _selectedType: { state: true },
        _selectedSubtype: { state: true },
        _selectedStatus: { state: true },
        _filterTags: { state: true },
        _dateFrom: { state: true },
        _dateTo: { state: true },
        _isMobile: { state: true },
        _mobileTab: { state: true },
        _currentEntityId: { state: true },
        _selectedIds: { state: true },
        _viewMode: { state: true },
        _listMenu: { state: true },
        _entitiesMergeFirstId: { state: true },
        _mergeDragSourceId: { state: true },
        _mergeDropHoverId: { state: true },
    };
    declare _query: string;
    declare _searchMode: string;
    declare _selectedType: string | null;
    declare _selectedSubtype: string | null;
    declare _selectedStatus: string | null;
    declare _filterTags: string[];
    declare _dateFrom: string | null;
    declare _dateTo: string | null;
    declare _isMobile: boolean;
    declare _mobileTab: string;
    declare _currentEntityId: string | null;
    declare _selectedIds: Set<string>;
    declare _viewMode: string;
    declare _listMenu: { anchor: HTMLElement; entityId: string | null } | null;
    declare _mergeDragSourceId: string;
    declare _mergeDropHoverId: string;

    static override styles: CSSResultGroup = [
        NetworkleNamespacePage.styles,
        networklePageHeaderStyles,
        surfaceActionStyles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                position: relative;
                width: 100%;
                height: 100%;
                min-height: 0;
                min-width: 0;
                overflow: hidden;
            }

            .page-toolbar {
                display: grid;
                grid-template-columns: minmax(0, 1fr);
                flex: none;
                gap: var(--space-2);
                padding-bottom: var(--space-2);
                min-width: 0;
                max-block-size: max(60%, calc(100% - 12rem));
                overflow: auto;
                overscroll-behavior: contain;
            }
            platform-filter-bar {
                margin: 0;
                min-width: 0;
            }
            .filter-tags {
                flex: 1 1 14rem;
                min-width: 0;
            }
            .quick-filters {
                margin-bottom: var(--space-2);
                display: flex;
                align-items: center;
                gap: var(--space-2);
                min-width: 0;
            }
            .filters-row {
                display: flex;
                flex-wrap: wrap;
                align-items: center;
                gap: var(--space-2);
                min-width: 0;
            }

            .filter-chip {
                --_surface-hover: var(--networkle-surface);
                display: inline-flex;
                align-items: center;
                justify-content: center;
                gap: var(--space-1);
                min-height: var(--control-height-dense);
                padding: var(--space-1) var(--space-3);
                border-radius: var(--radius-full);
                border: 1px solid var(--glass-border-subtle);
                background: var(--networkle-surface-muted);
                box-shadow: var(--platform-btn-edge);
                color: var(--text-secondary);
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
                cursor: pointer;
                transition: var(--motion-transition-colors);
                max-width: 100%;
                overflow-wrap: anywhere;
            }
            .filter-chip[aria-pressed="true"] {
                --_surface-hover: var(--selection-bg);
                background: var(--selection-bg);
                border-color: var(--selection-stroke);
                color: var(--selection-text);
            }

            .filter-chip-group {
                display: contents;
            }

            .filter-divider {
                width: 1px;
                height: 20px;
                background: var(--networkle-stroke);
                flex-shrink: 0;
            }

            .bulk-actions {
                flex-shrink: 0;
                padding: var(--space-1) var(--space-2);
                display: inline-flex;
                align-items: center;
                gap: 6px;
                margin-left: auto;
            }
            .bulk-badge {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                min-width: 22px;
                height: 22px;
                padding: 0 6px;
                border-radius: var(--radius-full);
                background: var(--accent);
                color: var(--text-on-accent);
                font-size: 11px;
                font-weight: 700;
            }
            .layout {
                display: grid;
                grid-template-columns: minmax(0, 1fr);
                grid-template-rows: minmax(0, 1fr);
                flex: 1 1 0%;
                min-height: 0;
                overflow: hidden;
            }

            .list-panel {
                display: flex;
                flex-direction: column;
                min-height: 0;
                min-width: 0;
                height: 100%;
                align-self: stretch;
                overflow: hidden;
                position: relative;
            }
            .reflect-ask-panel { display: block; margin-bottom: var(--space-2); }
            .list-results[aria-busy="true"] { opacity: var(--opacity-disabled); }
            .list-overlay {
                display: grid;
                place-items: center;
                padding: var(--space-2);
            }
            .cards-scroll {
                flex: 1;
                overflow-y: auto;
                overflow-x: auto;
                min-height: 0;
                min-width: 0;
                padding: var(--space-1);
                box-sizing: border-box;
            }

            .cards-grid {
                display: grid;
                grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
                gap: var(--space-3);
                align-content: start;
                width: 100%;
                min-width: 0;
                box-sizing: border-box;
            }

            .entities-table-wrap {
                overflow-x: auto;
                width: 100%;
            }

            .entities-table {
                min-width: 860px;
                width: 100%;
                border-collapse: collapse;
                table-layout: fixed;
                color: var(--text-primary);
                font-size: var(--text-sm);
            }

            .entities-table thead {
                background: var(--bg-surface);
            }

            .entities-table th {
                height: 48px;
                padding: 0 16px;
                text-align: left;
                color: var(--text-primary);
                font-weight: 700;
                white-space: nowrap;
            }

            .entities-table th.table-col-actions,
            .entities-table td.table-col-actions {
                width: calc(var(--control-min-tap-target) + var(--space-2));
                padding-inline: var(--space-1);
                text-align: center;
            }

            .entities-table th.table-col-name { width: 32%; }
            .entities-table th.table-col-desc { width: 38%; }
            .entities-table th.table-col-type { width: 16%; }
            .entities-table th.table-col-date { width: 14%; }

            .entities-table tbody tr {
                border-bottom: 1px solid color-mix(in srgb, var(--text-primary) 6%, transparent);
            }
            .entities-table tbody tr.active,
            .entities-table tbody tr.selected {
                background: var(--selection-bg);
            }

            .entities-table td {
                height: 64px;
                padding: 8px 16px;
                vertical-align: middle;
                min-width: 0;
            }

            .table-name-cell {
                display: flex;
                align-items: center;
                gap: 12px;
                min-width: 0;
            }

            .card-type-icon, .table-type-icon, .card-type-badge, .table-type-badge {
                background: color-mix(in srgb, var(--entity-type-color) 14%, transparent);
                color: color-mix(in srgb, var(--entity-type-color) 28%, var(--text-primary));
            }

            .table-type-icon {
                width: 44px;
                height: 44px;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                border-radius: var(--radius-full);
                flex-shrink: 0;
            }

            .table-name {
                display: grid;
                justify-items: start;
                min-width: 0;
                gap: var(--space-1);
                font-weight: var(--font-medium);
            }
            .row-title, .card-title {
                display: -webkit-box;
                -webkit-box-orient: vertical;
                -webkit-line-clamp: 2;
                overflow-wrap: anywhere;
                overflow: hidden;
                min-width: 0;
            }

            .table-description {
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
                color: var(--text-secondary);
            }

            .table-type-badge {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                min-height: 26px;
                max-width: 100%;
                padding: 0 12px;
                border-radius: var(--radius-full);
                font-size: 12px;
                font-weight: 500;
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }

            .table-date {
                color: var(--text-secondary);
                white-space: nowrap;
            }

            .loading-more {
                text-align: center;
                padding: var(--space-3);
                color: var(--text-secondary);
                font-size: var(--text-sm);
            }
            .scroll-sentinel { height: 1px; }

            .card-score {
                isolation: isolate;
                display: flex;
                align-items: center;
                gap: 6px;
                height: 16px;
                position: relative;
                background: var(--glass-bg-subtle);
                border-radius: var(--radius-full);
                overflow: hidden;
                flex-shrink: 0;
                min-width: 0;
                width: 100%;
                max-width: 100%;
            }
            .card-score .score-bar { ${scoreBar} }
            .card-score .score-label {
                position: relative;
                z-index: 1;
                font-size: 10px;
                font-weight: 600;
                padding-left: 6px;
            }
            .card-score .match-type-badge { ${scoreBadge} }

            .entity-card-item {
                border: 1px solid var(--glass-border-subtle);
                background: var(--bg-surface);
                border-radius: var(--radius-xl);
                padding: var(--space-4);
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
                min-height: 150px;
                min-width: 0;
                max-width: 100%;
                box-sizing: border-box;
                box-shadow: var(--platform-btn-edge);
                transition: var(--motion-transition-colors);
            }
            .entity-card-item, .entities-table tbody tr {
                position: relative;
                isolation: isolate;
            }
            .row-action.surface-action {
                z-index: 1;
                --_surface-hover-border: var(--selection-stroke);
            }
            .row-commands, platform-work-item-badge, .semantic-index-icon {
                position: relative;
                z-index: 2;
            }
            platform-work-item-badge {
                align-self: flex-start;
                min-width: 0;
                max-width: 100%;
            }
            .row-commands {
                display: inline-grid;
                place-items: center;
                flex: none;
                width: var(--control-height-dense);
                height: var(--control-height-dense);
                padding: 0;
                background: transparent;
                border: 1px solid transparent;
                border-radius: var(--radius-full);
                color: var(--text-secondary);
                cursor: pointer;
                transition: var(--motion-transition-colors);
            }
            .row-commands platform-icon { pointer-events: none; }
            .row-commands[aria-expanded="true"], .merge-mark {
                color: var(--selection-text);
                background: var(--selection-bg);
                border-radius: var(--radius-md);
            }
            .merge-mark {
                align-self: flex-start;
                font-size: var(--text-sm);
                padding: var(--space-1) var(--space-2);
                overflow-wrap: anywhere;
            }
            .selected .row-action { border-color: var(--accent); }
            .merge-drop-hover .row-action { outline: var(--focus-outline); outline-offset: -2px; }
            .merge-drag-source { opacity: var(--opacity-disabled); }
            @media (forced-colors: active) {
                .selected .row-action { border: 2px solid Highlight; }
                .entity-card-item { border-color: CanvasText; }
            }
            .row-action[aria-expanded="true"] { border-color: var(--selection-stroke); }
            .entity-card-item.active {
                border-color: var(--selection-stroke);
                background: color-mix(in srgb, var(--selection-bg) 82%, var(--bg-surface));
            }
            .entity-card-item.selected {
                border-color: var(--accent);
                background: color-mix(in srgb, var(--info) 6%, transparent);
                box-shadow: 0 0 0 1px var(--accent);
            }
            .card-header {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                min-width: 0;
            }
            .card-header-main {
                flex: 1;
                min-width: 0;
                display: flex;
                flex-direction: column;
                gap: 6px;
            }
            .card-type-icon {
                width: 36px;
                height: 36px;
                display: flex;
                align-items: center;
                justify-content: center;
                border-radius: var(--radius-lg);
                flex-shrink: 0;
            }
            .card-title {
                font-size: var(--text-base);
                line-height: 1.35;
                font-weight: var(--font-semibold);
                color: var(--text-primary);
                margin: 0;
            }
            .semantic-index-icon {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                flex-shrink: 0;
                width: 32px;
                height: 32px;
                border-radius: var(--radius-md);
                color: var(--text-tertiary);
            }
            .semantic-index-icon--pending_embedding {
                color: color-mix(in srgb, var(--warning) 90%, var(--text-primary));
            }
            .semantic-index-icon--absent {
                opacity: 0.85;
            }
            .card-description {
                margin: 0;
                color: var(--text-secondary);
                font-size: 13px;
                line-height: 18px;
                overflow: hidden;
                text-overflow: ellipsis;
                display: -webkit-box;
                -webkit-line-clamp: 2;
                -webkit-box-orient: vertical;
                overflow-wrap: anywhere;
                word-break: break-word;
                min-width: 0;
            }

            .card-footer {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: 8px;
                margin-top: auto;
                min-width: 0;
            }
            .card-type-badge {
                display: inline-flex;
                align-items: center;
                gap: 4px;
                padding: 0 10px;
                min-height: 22px;
                min-width: 0;
                font-size: 11px;
                border-radius: var(--radius-full);
                font-weight: 500;
                border: none;
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
                background: var(--networkle-surface-tint);
                color: var(--text-secondary);
                flex: 0 1 auto;
            }
            .card-meta { color: var(--text-tertiary); font-size: 11px; }
            platform-empty-state { min-height: 200px; }
            .detail-panel {
                display: flex;
                flex-direction: column;
                min-height: 0;
                height: 100%;
                align-self: stretch;
                overflow: hidden;
                box-sizing: border-box;
                min-width: 0;
            }

            .detail-panel > networkle-entity-detail-page {
                flex: 1 1 0%;
                min-height: 0;
                min-width: 0;
                width: 100%;
                height: 100%;
            }

            .detail-backdrop {
                position: absolute;
                inset: 0;
                z-index: 30;
                display: block;
                width: 100%;
                height: 100%;
                border: 0;
                padding: 0;
                margin: 0;
                appearance: none;
                font: inherit;
                background: color-mix(in srgb, var(--networkle-surface) 34%, transparent);
                backdrop-filter: blur(2px);
                -webkit-backdrop-filter: blur(2px);
                cursor: default;
            }

            .detail-panel:focus-visible {
                outline: var(--focus-outline);
                outline-offset: -2px;
            }
            @media (prefers-reduced-motion: no-preference) {
                .detail-backdrop, .detail-panel--overlay {
                    transition: var(--motion-transition-surface);
                }
                @starting-style {
                    .detail-backdrop, .detail-panel--overlay { opacity: 0; }
                    .detail-panel--overlay { transform: translateX(var(--space-3)); }
                }
            }
            .detail-backdrop:focus-visible {
                outline: 2px solid var(--accent);
                outline-offset: -4px;
            }

            .detail-panel.detail-panel--overlay {
                position: absolute;
                top: 0;
                right: 0;
                bottom: 0;
                z-index: 31;
                width: min(42vw, 520px);
                max-width: calc(100% - var(--space-8));
                min-width: 360px;
                height: 100%;
                margin-left: 0;
                background: var(--networkle-surface);
                border: 1px solid var(--networkle-stroke);
                border-right: none;
                border-radius: var(--radius-xl) 0 0 var(--radius-xl);
                box-shadow: -10px 0 36px color-mix(in srgb, var(--text-primary) 10%, transparent);
            }

            @media (max-width: 767px) {
                :host {
                    padding: 0;
                    box-sizing: border-box;
                }
                .layout {
                    padding-left: var(--platform-mobile-sticky-header-padding-left);
                    padding-right: var(--platform-mobile-sticky-header-padding-right);
                    padding-bottom: max(var(--space-2), var(--platform-safe-bottom));
                    box-sizing: border-box;
                    min-width: 0;
                }
                .mobile-tabs {
                    display: flex;
                    gap: var(--space-2);
                    padding: var(--space-2) var(--platform-mobile-sticky-header-padding-right) var(--space-2) var(--platform-mobile-sticky-header-padding-left);
                    flex-shrink: 0;
                    box-sizing: border-box;
                }
                .page-toolbar {
                    padding: var(--space-2) 0 var(--space-1);
                    box-sizing: border-box;
                }
                .filter-divider { display: none; }
                .quick-filters { align-items: flex-start; }
                .quick-filters > platform-button { flex: none; }
                .list-panel, .detail-panel { display: none; }
                .list-panel.mobile-active { display: flex; flex: 1; min-height: 0; }
                .detail-panel.mobile-active {
                    display: flex;
                    flex: 1;
                    min-height: 0;
                    overflow: hidden;
                }
                .layout.layout--mobile-entity-detail {
                    padding-left: env(safe-area-inset-left, 0px);
                    padding-right: env(safe-area-inset-right, 0px);
                }
                .detail-backdrop {
                    display: none;
                }
                .cards-scroll { padding: var(--space-1) 0 var(--space-2); }
                .cards-grid { grid-template-columns: 1fr; gap: var(--space-2); }
                .entities-table { min-width: 760px; }
                .entity-card-item { padding: 14px; min-height: 0; gap: 8px; border-radius: var(--radius-md); }
            }
        `,
    ];

    private _entities: ControllerFor<'networkle/entities_list'>;
    private _entityTypes: ResourceController;
    private _bulkDelete: ControllerFor<'networkle/entity_bulk_delete'>;
    private _bulkUpdate: ControllerFor<'networkle/entity_bulk_update'>;
    private _authSel: SelectController<AuthUser | null>;
    private _routeKeySel: SelectController<string | null>;
    declare _entitiesMergeFirstId: string;
    private _debounceTimer: ReturnType<typeof setTimeout> | null;
    private _scrollObserver: IntersectionObserver | null;
    private _onEmbeddedDetailLeftGraphTab: () => void;

    get open(): boolean {
        return Boolean(this._currentEntityId) && (!this._isMobile || this._mobileTab === 'card');
    }

    constructor() {
        super();
        trackModalLayer(this, () => this._closeEntityDetail(), 'popover');
        this._query = '';
        this._searchMode = 'hybrid';
        this._selectedType = null;
        this._selectedSubtype = null;
        this._selectedStatus = null;
        this._filterTags = [];
        this._dateFrom = null;
        this._dateTo = null;
        this._isMobile = typeof window !== 'undefined' && window.innerWidth <= 767;
        this._mobileTab = 'list';
        this._currentEntityId = null;
        this._selectedIds = new Set();
        this._viewMode = readNetworkleListViewMode('entities', 'cards');
        this._listMenu = null;
        this._mergeDragSourceId = '';
        this._mergeDropHoverId = '';
        this._entitiesMergeFirstId = '';
        this._debounceTimer = null;
        this._scrollObserver = null;
        this._entities = this.useCursorList('networkle/entities_list');
        this._entityTypes = this.useResource('networkle/entity_types');
        this._bulkDelete = this.useOp('networkle/entity_bulk_delete');
        this._bulkUpdate = this.useOp('networkle/entity_bulk_update');

        this._authSel = this.select((state) => state.auth.user);
        this._routeKeySel = this.select((state) => state.router.routeKey);
        this._onEmbeddedDetailLeftGraphTab = () => {
            const ns = this._currentNamespace();
            this._entityTypes.load({ namespace: networkleNamespaceForOptionalQuery(ns) });
        };
    }

    override connectedCallback(): void {
        super.connectedCallback();
        if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
            const mql = window.matchMedia('(max-width: 767px)');
            this.useDomEvent(mql, 'change', (e: MediaQueryListEvent) => { this._isMobile = e.matches; });
            this._isMobile = mql.matches;
        }

        this.useEvent(CoreEvents.UI_NAMESPACE_CHANGED, () => {
            this._clearListSelection();
            this._reloadAll();
        });
        this.useEvent(CoreEvents.AUTH_COMPANY_SWITCHED, () => this._clearListSelection());
        this.useEvent(CoreEvents.ROUTER_ROUTE_CHANGED, () => {
            this._applyEntityQueryFromLocation();
            if (this._routeKeySel.value === 'entities') {
                this._reloadList();
            }
        });

        this.useEvent('networkle/entity_merge/succeeded', () => this._clearListSelection());

        this._applyEntityQueryFromLocation();
        this._reloadAll();
    }

    override firstUpdated(changed: PropertyValues<this>): void {
        super.firstUpdated(changed);
        const root = this.shadowRoot;
        if (root) {
            this.useDomEvent(root, 'networkle-embedded-detail-left-graph-tab', () => this._onEmbeddedDetailLeftGraphTab());
        }
    }

    override disconnectedCallback(): void {
        if (this._debounceTimer) {
            clearTimeout(this._debounceTimer);
            this._debounceTimer = null;
        }
        this._disconnectScrollObserver();
        super.disconnectedCallback();
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        this._setupScrollObserver();
        if (changed.has('_currentEntityId') && this.open) {
            this.renderRoot.querySelector<HTMLElement>('.detail-panel')?.focus({ preventScroll: true });
        }
    }

    _setupScrollObserver() {
        const sentinel = this._entities.hasMore && !this._entities.loading && !this._entities.loadingMore
            ? this.renderRoot.querySelector('.scroll-sentinel')
            : null;
        if (sentinel === this._observedSentinel) return;
        this._disconnectScrollObserver();
        if (!sentinel) return;
        this._observedSentinel = sentinel;
        const scrollContainer = this.renderRoot.querySelector('.cards-scroll');
        this._scrollObserver = new IntersectionObserver(
            (entries: IntersectionObserverEntry[]) => {
                const entry = entries[0];
                if (entry?.isIntersecting && entry.target === this._observedSentinel && this._entities.hasMore && !this._entities.loadingMore && !this._entities.loading) {
                    this._entities.loadMore();
                }
            },
            { root: scrollContainer, rootMargin: '200px' },
        );
        this._scrollObserver.observe(sentinel);
    }

    private _observedSentinel: Element | null = null;

    _disconnectScrollObserver() {
        this._observedSentinel = null;
        if (this._scrollObserver) {
            this._scrollObserver.disconnect();
            this._scrollObserver = null;
        }
    }

    _currentNamespace(): string | null {
        return this._networkleNamespaceSel.value;
    }

    _applyEntityQueryFromLocation() {
        if (typeof window === 'undefined') {
            return;
        }
        const rk = this._routeKeySel.value;
        if (rk !== 'entities') {
            return;
        }
        const sp = new URLSearchParams(window.location.search);
        const et = sp.get('entity_type');
        const es = sp.get('entity_subtype');
        this._selectedType = et !== null && et.length > 0 ? et : null;
        this._selectedSubtype = es !== null && es.length > 0 ? es : null;
    }

    _buildFilters(): Record<string, unknown> {
        const filters: Record<string, unknown> = {};
        const ns = this._currentNamespace();
        if (typeof ns === 'string' && ns.length > 0) filters.namespace = ns;
        if (this._selectedType) filters.entity_type = this._selectedType;
        if (this._selectedSubtype) filters.entity_subtype = this._selectedSubtype;
        if (this._selectedStatus) filters.status = this._selectedStatus;
        if (this._query.trim().length > 0) {
            filters.q = this._query.trim();
            filters.search_mode = this._searchMode;
        }
        if (this._filterTags.length > 0) filters.tags = [...this._filterTags];
        if (this._dateFrom) filters.date_from = this._dateFrom;
        if (this._dateTo) filters.date_to = this._dateTo;
        return filters;
    }

    _reloadAll() {
        const ns = this._currentNamespace();
        this._entityTypes.load({ namespace: networkleNamespaceForOptionalQuery(ns) });
        this._reloadList();
    }

    _reloadList() {
        this.renderRoot?.querySelector('.cards-scroll')?.scrollTo({ top: 0 });
        if (this._debounceTimer) clearTimeout(this._debounceTimer);
        this._debounceTimer = null;
        this._closeListMenu(false);
        this._entities.load(this._buildFilters());
    }

    _reloadListDebounced() {
        if (this._debounceTimer) clearTimeout(this._debounceTimer);
        this._debounceTimer = setTimeout(() => {
            this._debounceTimer = null;
            this._reloadList();
        }, 300);
    }

    _onSearchInput(event: CustomEvent<{ value: string }>) {
        this._query = event.detail.value;
        this._reloadListDebounced();
    }

    _onSearchModeChange(mode: string): void {
        this._searchMode = mode;
        if (this._query.trim().length > 0) this._reloadListDebounced();
    }

    _normalizedListSubtype(typeRow: Record<string, unknown>): string | null {
        const s = typeRow.list_entity_subtype;
        if (s === undefined || s === null) {
            return null;
        }
        if (typeof s !== 'string') {
            throw new Error('NetworkleEntitiesPage: list_entity_subtype must be string or null');
        }
        if (s.length === 0) {
            return null;
        }
        return s;
    }

    _isEntityTypeChipActive(typeRow: Record<string, unknown>): boolean {
        if (typeof typeRow.list_entity_type !== 'string' || typeRow.list_entity_type.length === 0) {
            throw new Error('NetworkleEntitiesPage: list_entity_type required on entity type row');
        }
        const expSub = this._normalizedListSubtype(typeRow);
        if (this._selectedType !== typeRow.list_entity_type) {
            return false;
        }
        const selSub = this._selectedSubtype === null || this._selectedSubtype === undefined
            ? null
            : this._selectedSubtype;
        return selSub === expSub;
    }

    _onEntityTypeChipToggle(typeRow: Record<string, unknown>): void {
        if (this._isEntityTypeChipActive(typeRow)) {
            this._selectedType = null;
            this._selectedSubtype = null;
        } else {
            const listType = typeRow.list_entity_type;
            if (typeof listType !== 'string' || listType.length === 0) {
                throw new Error('NetworkleEntitiesPage: list_entity_type required on entity type row');
            }
            this._selectedType = listType;
            this._selectedSubtype = this._normalizedListSubtype(typeRow);
        }
        this._reloadList();
    }

    _entityTypeChipGroups() {
        return _entityTypeChipGroups(this._entityTypes.items);
    }

    _onStatusSelect(status: string | null): void {
        this._selectedStatus = this._selectedStatus === status ? null : status;
        this._reloadList();
    }

    _goToImportWizard() {
        this.navigate('namespace_imports');
    }

    _onClearFilters() {
        this._query = '';
        this._selectedType = null;
        this._selectedSubtype = null;
        this._selectedStatus = null;
        this._filterTags = [];
        this._dateFrom = null;
        this._dateTo = null;
        this._searchMode = 'hybrid';
        const bar = this.renderRoot.querySelector('platform-filter-bar');
        if (bar instanceof PlatformFilterBar) {
            bar.collapse();
            bar.querySelector<HTMLElement>('[slot="search"]')?.focus({ preventScroll: true });
        }
        this._reloadList();
    }

    _onTagsChange(event: CustomEvent<{ value: string[] }>): void {
        this._filterTags = event.detail.value;
        this._reloadListDebounced();
    }

    _onDateRangeChange(e: CustomEvent) {
        const detail = e.detail;
        if (!detail || detail.selection !== 'range') {
            throw new Error('platform-date-picker must use selection=range');
        }
        const value = detail.value;
        if (value === null) {
            this._dateFrom = null;
            this._dateTo = null;
            this._reloadList();
            return;
        }
        if (!value || typeof value !== 'object') {
            throw new Error('Date range value must be object or null');
        }
        const start: unknown = value.start === '' ? null : value.start;
        const end: unknown = value.end === '' ? null : value.end;
        if ((start !== null && !isCalendarDay(start)) || (end !== null && !isCalendarDay(end))) {
            throw new Error('Date range must be ISO (YYYY-MM-DD)');
        }
        this._dateFrom = start;
        this._dateTo = end;
        this._reloadList();
    }

    _onMobileTab(tab: string): void { this._mobileTab = tab; }

    _setViewMode(mode: string): void {
        if (mode !== 'cards' && mode !== 'table') {
            throw new Error('NetworkleEntitiesPage._setViewMode: mode must be cards|table');
        }
        this._closeListMenu(false);
        this._viewMode = mode;
        writeNetworkleListViewMode('entities', mode);
    }

    _onEmbeddedEntityRemoved() {
        this._dismissEntityDetail();
    }

    private async _changeDetail(next: string | null): Promise<void> {
        const previous = this._currentEntityId;
        const detail = this.renderRoot.querySelector<NetworkleEntityDetailPage>('networkle-entity-detail-page');
        if (next !== previous && detail?.hasPendingChanges && !await detail.confirmLeave()) return;
        if (!this.isConnected || previous !== this._currentEntityId) return;
        if (next === null) this._dismissEntityDetail();
        else {
            this._currentEntityId = next;
            this._mobileTab = 'card';
        }
    }

    _closeEntityDetail(): void {
        void this._changeDetail(null);
    }

    private _dismissEntityDetail(): void {
        if (!this._currentEntityId) return;
        const id = this._currentEntityId;
        this._currentEntityId = null;
        this._mobileTab = 'list';
        this._onEmbeddedDetailLeftGraphTab();
        void this.updateComplete.then(() => {
            if (this._currentEntityId || !this.isConnected) return;
            const origin = this.renderRoot.querySelector<HTMLElement>(`[data-entity-id="${CSS.escape(id)}"]`);
            const target = origin ?? this.renderRoot.querySelector<HTMLElement>('.search-box');
            target?.focus({ preventScroll: true });
        });
    }

    _onSelectEntity(entityId: string): void {
        void this._changeDetail(this._currentEntityId === entityId && this.open ? null : entityId);
    }

    _onCreateEntity() {
        this.navigate('entity_new');
    }

    _filterCount(): number {
        return this._filterTags.length + Number(Boolean(this._dateFrom || this._dateTo))
            + Number(this._searchMode !== 'hybrid');
    }

    _hasActiveFilters() {
        return Boolean(this._selectedType || this._selectedSubtype || this._selectedStatus
            || this._query.trim() || this._filterCount());
    }

    _entityTypeConfig(entity: EntityResponse): { icon: string; color: string; label: string } {
        const items = this._entityTypes.items;
        if (Array.isArray(items)) {
            const subtype = typeof entity.entity_subtype === 'string' && entity.entity_subtype.length > 0
                ? entity.entity_subtype
                : '';
            const rootType = typeof entity.entity_type === 'string' ? entity.entity_type : '';
            const typeId = subtype.length > 0 ? subtype : rootType;
            const match = items.find((row) => isPlainRecord(row) && row.type_id === typeId);
            if (isPlainRecord(match)) {
                const nm = typeof match.name === 'string' ? match.name : '';
                const label = nm.length > 0 ? nm : typeId;
                return {
                    icon: this._resolveIconName(match.icon),
                    color: typeof match.color === 'string' && match.color.length > 0 ? match.color : 'var(--text-tertiary)',
                    label,
                };
            }
        }
        const et = typeof entity.entity_type === 'string' ? entity.entity_type : '';
        return { icon: 'folder', color: 'var(--text-tertiary)', label: et.length > 0 ? et : 'entity' };
    }

    _resolveIconName(iconName: unknown): string {
        if (iconName === 'file') return 'folder';
        if (typeof iconName === 'string' && /^[a-z0-9-]+$/i.test(iconName)) return iconName;
        return 'folder';
    }

    _formatDate(dateString: unknown): string {
        if (dateString === null || dateString === undefined || dateString === '') return '';
        if (typeof dateString !== 'string' && typeof dateString !== 'number' && !(dateString instanceof Date)) {
            throw new Error('entities-page: date must be a string, number, or Date');
        }
        const locale = this.platformLocale.trim() || 'en';
        return formatPlatformDate(dateString, locale, { day: 'numeric', month: 'short' });
    }

    _getLimitedText(text: unknown, maxLength = 140): string {
        if (typeof text !== 'string') return '';
        const normalized = text.trim();
        if (normalized.length <= maxLength) return normalized;
        return `${normalized.slice(0, maxLength).trimEnd()}...`;
    }

    _isEntityOwner(entity: EntityResponse): boolean {
        const user = this._authSel.value;
        if (user === null || typeof entity.user_id !== 'string') return false;
        const userId = user.user_id;
        if (typeof userId !== 'string') return false;
        return entity.user_id === userId;
    }

    private get _bulkBusy() {
        return this._bulkDelete.busy || this._bulkUpdate.busy;
    }

    _onToggleSelect(entityId: string, checked: boolean): void {
        if (this._bulkBusy) return;
        const ids = new Set(this._selectedIds);
        if (checked) ids.add(entityId);
        else ids.delete(entityId);
        if (!ids.size) this._listMenu = null;
        this._selectedIds = ids;
    }

    _clearListSelection() {
        this._onBulkClear();
        this._entitiesMergeFirstId = '';
        this._clearMergeDnDVisual();
    }

    _onBulkClear() {
        this._listMenu = null;
        this._selectedIds = new Set();
    }

    _toggleListMenu(event: MouseEvent, entityId: string | null) {
        const anchor = event.currentTarget;
        if (!(anchor instanceof HTMLElement)) return;
        this._listMenu = this._listMenu?.anchor === anchor ? null : { anchor, entityId };
    }

    _closeListMenu(restoreFocus: boolean) {
        if (restoreFocus) this._listMenu?.anchor.focus({ preventScroll: true });
        this._listMenu = null;
    }

    async _onBulkDelete() {
        const selection = this._selectedIds;
        if (!selection.size) return;
        const confirmed = await platformConfirm(
            this.t('entities_page.delete_entity_confirm', { name: `${selection.size}` }),
            {
                title: this.t('entities.bulk.delete'),
                variant: 'danger',
                confirmVariant: 'danger',
                confirmText: this.t('delete', {}, 'common'),
                cancelText: this.t('cancel', {}, 'common'),
            },
        );
        if (!confirmed || selection !== this._selectedIds || !this.isConnected) return;
        await this._applyBulkChange([...selection], null);
    }

    async _onBulkUpdateStatus(status: string) {
        if (!ENTITY_STATUS_VALUES.includes(status) || !this._selectedIds.size) return;
        await this._applyBulkChange([...this._selectedIds], status);
    }

    async _applyBulkChange(ids: string[], status: string | null) {
        if (this._bulkBusy) return;
        const selection = this._selectedIds;
        const completed = status === null
            ? (await this._bulkDelete.run({ entity_ids: ids }))?.deleted
            : (await this._bulkUpdate.run({ items: ids.map(entity_id => ({ entity_id, updates: { status } })) }))
                ?.updated.map(entity => entity.entity_id);
        if (!this.isConnected || selection !== this._selectedIds) return;
        if (!completed?.length) {
            const code = status === null ? this._bulkDelete.failureCode : this._bulkUpdate.failureCode;
            const fallback = status === null ? 'networkle:toast.entity.bulk_delete_failed' : 'networkle:toast.entity.bulk_update_failed';
            this.toast(code === 'forbidden' ? 'networkle:toast.entity.bulk_forbidden' : fallback, { type: 'error' });
            return;
        }
        const confirmed = new Set(completed);
        this._selectedIds = new Set([...selection].filter(id => !confirmed.has(id)));
        if (status === null && confirmed.has(this._entitiesMergeFirstId)) this._entitiesMergeFirstId = '';
        const failed = ids.filter(id => !confirmed.has(id)).length;
        if (failed) {
            this.toast('networkle:toast.entity.bulk_partial', { type: 'warning', vars: { failed, count: ids.length } });
            return;
        }
        this.toast(status === null ? 'networkle:toast.entity.bulk_deleted' : 'networkle:toast.entity.bulk_updated', { type: 'success' });
    }

    async _confirmDeleteEntity(entity: EntityResponse | null): Promise<void> {
        if (!entity || typeof entity.entity_id !== 'string') return;
        const displayName = typeof entity.name === 'string' && entity.name.trim().length > 0
            ? entity.name.trim()
            : entity.entity_id;
        const confirmed = await platformConfirm(
            this.t('entities_page.delete_entity_confirm', { name: displayName }),
            {
                title: this.t('entities_page.delete_entity_title'),
                variant: 'danger',
                confirmVariant: 'danger',
                confirmText: this.t('delete', {}, 'common'),
                cancelText: this.t('cancel', {}, 'common'),
            },
        );
        if (!confirmed || !this.isConnected) return;
        const current = this._entities.items.find(row => row.entity_id === entity.entity_id);
        if (current && this._isEntityOwner(current)) await this._applyBulkChange([entity.entity_id], null);
    }

    _markOrMerge(id: string) {
        const marked = this._entitiesMergeFirstId;
        if (marked && marked !== id) {
            this._openMergeModal(marked, id);
        } else {
            this._entitiesMergeFirstId = marked ? '' : id;
        }
    }

    _openMergeModal(idA: unknown, idB: unknown): void {
        const a = typeof idA === 'string' ? idA.trim() : '';
        const b = typeof idB === 'string' ? idB.trim() : '';
        if (!a || !b || a === b) return;
        this._entitiesMergeFirstId = '';
        this.openModal('networkle.entity_merge', { entityIdA: a, entityIdB: b });
    }

    _clearMergeDnDVisual() {
        this._mergeDragSourceId = '';
        this._mergeDropHoverId = '';
    }

    _onMergeCardDragStart(event: DragEvent, entityId: unknown): void {
        if (this._isMobile) return;
        this._closeListMenu(false);
        const id = typeof entityId === 'string' ? entityId.trim() : '';
        if (!id) {
            event.preventDefault();
            return;
        }
        this._mergeDragSourceId = id;
        this._mergeDropHoverId = '';
        event.dataTransfer?.setData(MERGE_DRAG_MIME, id);
        if (event.dataTransfer) event.dataTransfer.effectAllowed = 'copyMove';
    }

    _onMergeCardDragOver(event: DragEvent, targetEntityId: unknown): void {
        if (this._isMobile) return;
        const sourceId = this._mergeDragSourceId;
        const tid = typeof targetEntityId === 'string' ? targetEntityId.trim() : '';
        if (!sourceId || !tid || sourceId === tid) return;
        event.preventDefault();
        if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
        if (this._mergeDropHoverId !== tid) this._mergeDropHoverId = tid;
    }

    _onMergeCardDragLeave(event: DragEvent, targetEntityId: unknown): void {
        if (this._isMobile) return;
        const tid = typeof targetEntityId === 'string' ? targetEntityId.trim() : '';
        const related = event.relatedTarget;
        const host = event.currentTarget;
        if (related instanceof Node && host instanceof Element && host.contains(related)) return;
        if (this._mergeDropHoverId === tid) this._mergeDropHoverId = '';
    }

    _onMergeCardDrop(event: DragEvent, targetEntityId: unknown): void {
        if (this._isMobile) return;
        event.preventDefault();
        const tid = typeof targetEntityId === 'string' ? targetEntityId.trim() : '';
        const sourceId = this._mergeDragSourceId;
        this._clearMergeDnDVisual();
        if (!sourceId || event.dataTransfer?.getData(MERGE_DRAG_MIME) !== sourceId) return;
        this._openMergeModal(sourceId, tid);
    }

    _renderPageHeader(count: number) {
        const mobile = this._isMobile;
        const title = this.t('entities.title');
        const table = this._viewMode === 'table';
        return html`
            <page-header full-bleed ?inert=${this.open && !mobile} .title=${title} .count=${count}>
                <platform-button slot="actions" class="cta-btn" icon="plus" variant="primary"
                    aria-label=${this.t('create', {}, 'common')} @click=${this._onCreateEntity}></platform-button>
                ${mobile ? html`<platform-icon name="plus" size="18"></platform-icon>` : this.t('create', {}, 'common')}
                </platform-button>
                ${mobile ? html`
                    <platform-button slot="actions" icon-only variant="ghost" density="compact"
                        aria-label=${this.t(table ? 'entities_page.view_cards' : 'entities_page.view_table')}
                        @click=${() => this._setViewMode(table ? 'cards' : 'table')}>
                        <platform-icon name=${table ? 'apps' : 'list'} size="18"></platform-icon>
                    </platform-button>
                    <platform-button slot="actions" icon-only variant="ghost" density="compact"
                        @click=${openNetworkleLaraAssistant} aria-label=${this.t('lara.assistant')}>
                        <platform-icon name="sparkle" size="18"></platform-icon>
                    </platform-button>
                ` : html`
                    <platform-segmented-control slot="actions" density="dense" icon-only
                        aria-label=${this.t('entities_page.view_mode')} .value=${this._viewMode}
                        .items=${[
                            { value: 'cards', icon: 'apps', title: this.t('entities_page.view_cards') },
                            { value: 'table', icon: 'list', title: this.t('entities_page.view_table') },
                        ]}
                        @change=${(event: CustomEvent<{ value: string }>) => this._setViewMode(event.detail.value)}
                    ></platform-segmented-control>
                `}
            </page-header>
        `;
    }

    _onEntityListClick(entity: EntityResponse, event: MouseEvent): void {
        const id = requireEntityId(entity);
        if (event.shiftKey) this._markOrMerge(id);
        else if (event.ctrlKey || event.metaKey) this._onToggleSelect(id, !this._selectedIds.has(id));
        else if (recordRoute(entity.entity_type) === 'note') this.navigate('note', { itemId: id });
        else this._onSelectEntity(id);
    }

    _renderToolbar() {
        return html`
            <div class="page-toolbar">
                <platform-filter-bar .activeCount=${this._filterCount()}>
                    <platform-modal-search-field slot="search" class="search-box" layout="fill"
                        .placeholder=${this.t('entities.search_placeholder')} .value=${this._query}
                        @change=${this._onSearchInput}
                    >
                        <platform-price-chip slot="suffix" action="retrieval" compact
                            ?text-only=${this._searchMode === 'text'} .retrieval=${ENTITY_RETRIEVAL_STAGES}></platform-price-chip>
                    </platform-modal-search-field>
                    <platform-segmented-control density="dense" ?full-width=${this._isMobile}
                        aria-label=${this.t('entity_filters.search_label')} .value=${this._searchMode}
                        .items=${SEARCH_MODES.map(value => ({ value, label: this.t(`entities.search_modes.${value}`) }))}
                        @change=${(event: CustomEvent<{ value: string }>) => this._onSearchModeChange(event.detail.value)}
                    ></platform-segmented-control>
                    <platform-field class="filter-tags" type="array" mode="edit" pill-density="compact"
                        aria-label=${this.t('entity_filters.tags_label')}
                        .placeholder=${this.t('entity_filters.tags_placeholder')}
                        .value=${this._filterTags} .config=${{ preserve_case: true }}
                        @change=${this._onTagsChange}
                    ></platform-field>
                    <platform-date-picker mode="date" selection="range" value-format="iso" compact
                        aria-label=${this.t('entity_filters.date_label')}
                        .value=${{ start: this._dateFrom, end: this._dateTo }}
                        @change=${this._onDateRangeChange}
                    ></platform-date-picker>
                </platform-filter-bar>
            </div>
        `;
    }

    _renderQuickFilters() {
        const chipGroups = this._entityTypeChipGroups();
        return html`
            <div class="quick-filters">
                <div class="filters-row">
                    ${chipGroups.map((group) => html`
                        <div class="filter-chip-group" role="group">
                            ${group.members.map((type: Record<string, unknown>) => html`
                                <button
                                    type="button"
                                    class="filter-chip surface-action"
                                    aria-pressed=${String(this._isEntityTypeChipActive(type))}
                                    @click=${() => this._onEntityTypeChipToggle(type)}
                                >
                                    <platform-icon name="${this._resolveIconName(type.icon)}" size="14"></platform-icon>
                                    ${type.name}
                                </button>
                            `)}
                        </div>
                    `)}
                    ${chipGroups.length > 0 ? html`<div class="filter-divider"></div>` : nothing}
                    ${STATUS_FILTERS.map((s) => html`
                        <button
                            class="filter-chip surface-action"
                            aria-pressed=${String(this._selectedStatus === s)}
                            type="button"
                            @click=${() => this._onStatusSelect(s)}
                        >
                            ${this.t(`entities_page.status_${s}`)}
                        </button>
                    `)}
                </div>
                ${this._hasActiveFilters() ? html`
                    <platform-button class="clear-filters-btn" density="compact" variant="ghost" icon="x"
                        ?icon-only=${this._isMobile} aria-label=${this.t('entity_filters.reset')}
                        @click=${this._onClearFilters}
                    >${this._isMobile ? nothing : this.t('entity_filters.reset')}</platform-button>
                ` : nothing}
            </div>
            ${this._renderBulkActions()}
        `;
    }

    _renderBulkActions() {
        if (this._selectedIds.size === 0) return nothing;
        return html`
            <div class="bulk-actions">
                <span class="bulk-badge">${this._selectedIds.size}</span>
                <platform-button class="bulk-status" density="compact" icon-only icon="edit"
                    aria-label=${this.t('entities.bulk.change_status')} .loading=${this._bulkUpdate.busy}
                    aria-expanded=${String(this._listMenu?.entityId === null)} ?disabled=${this._bulkBusy}
                    @click=${(event: MouseEvent) => this._toggleListMenu(event, null)}
                ></platform-button>
                <platform-button density="compact" icon-only ghost danger icon="trash"
                    .loading=${this._bulkDelete.busy} ?disabled=${this._bulkBusy} aria-label=${this.t('entities.bulk.delete')}
                    @click=${this._onBulkDelete}
                ></platform-button>
                <platform-button density="compact" icon-only ghost icon="close" ?disabled=${this._bulkBusy}
                    aria-label=${this.t('entities.bulk.cancel')} @click=${this._onBulkClear}
                ></platform-button>
            </div>
        `;
    }

    _entityCommands(entity: EntityResponse): PlatformMenuItem[] {
        const id = requireEntityId(entity);
        const selected = this._selectedIds.has(id);
        const mergeLabel = this._entitiesMergeFirstId === id ? 'entities_page.row_merge_cancel'
            : this._entitiesMergeFirstId ? 'entities_page.row_merge_finish' : 'entities_page.row_merge_start';
        const items: PlatformMenuItem[] = [
            { id: 'select', disabled: this._bulkBusy, label: this.t(selected ? 'entities_page.row_deselect' : 'entities_page.row_select'), selected },
            { id: 'merge', label: this.t(mergeLabel), selected: this._entitiesMergeFirstId === id },
        ];
        if (this._isEntityOwner(entity)) {
            items.push({
                id: 'delete', label: this.t('entities_page.delete_entity_tooltip'), icon: 'trash',
                danger: true, disabled: this._bulkBusy,
            });
        }
        return items;
    }

    _onListCommand(event: CustomEvent<{ id: string }>) {
        const menu = this._listMenu;
        if (!menu || !menu.anchor.isConnected) return;
        this._closeListMenu(true);
        const command = event.detail.id;
        const id = menu.entityId;
        if (id === null) {
            void this._onBulkUpdateStatus(command);
            return;
        }
        const entity = this._entities.items.find(item => requireEntityId(item) === id);
        if (!entity || !this._entityCommands(entity).some(item => item.id === command && !item.disabled)) return;
        if (command === 'select') this._onToggleSelect(id, !this._selectedIds.has(id));
        if (command === 'merge') this._markOrMerge(id);
        if (command === 'delete') void this._confirmDeleteEntity(entity);
    }

    _renderListMenu(rows: readonly EntityResponse[]) {
        const menu = this._listMenu;
        if (!menu) return nothing;
        const entity = menu.entityId === null ? null : rows.find(item => requireEntityId(item) === menu.entityId);
        if (entity === undefined) return nothing;
        const commands = entity ? this._entityCommands(entity)
            : ENTITY_STATUS_VALUES.map(id => ({ id, label: this.t(`entities.status.${id}`) }));
        const label = entity ? this.t('entities_page.row_actions', { name: entity.name }) : this.t('entities.bulk.change_status');
        return html`
            <platform-popover role="presentation" placement="bottom-end" .anchor=${menu.anchor} open
                @popover-open=${() => this.renderRoot.querySelector<PlatformMenu>('.list-panel platform-menu')?.focusFirstItem()}
                @popover-dismiss=${(event: CustomEvent<{ reason: string }>) => this._closeListMenu(event.detail.reason === 'escape')}
            >
                <platform-menu aria-label=${label} .items=${commands} @menu-select=${this._onListCommand}></platform-menu>
            </platform-popover>
        `;
    }

    _renderOpenEntity(entity: EntityResponse) {
        const id = requireEntityId(entity);
        const label = this._selectedIds.has(id) ? this.t('entities_page.row_selected', { name: entity.name }) : entity.name;
        return html`<button class="surface-action row-action" type="button" data-entity-id=${id}
            aria-label=${label} aria-expanded=${recordRoute(entity.entity_type) === 'note' ? nothing : String(this._currentEntityId === id)}
            @click=${(event: MouseEvent) => this._onEntityListClick(entity, event)}
        ></button>`;
    }

    _renderRowCommands(entity: EntityResponse) {
        const id = requireEntityId(entity);
        const label = this.t('entities_page.row_actions', { name: entity.name });
        return html`<button class="surface-action row-commands" type="button"
            aria-label=${label} aria-haspopup="menu" aria-expanded=${String(this._listMenu?.entityId === id)}
            title=${this._isMobile ? label : this.t('entities_page.row_drag_hint')}
            draggable=${String(!this._isMobile)}
            @dragstart=${(event: DragEvent) => this._onMergeCardDragStart(event, id)}
            @dragend=${this._clearMergeDnDVisual}
            @click=${(event: MouseEvent) => this._toggleListMenu(event, id)}
        ><platform-icon name="more" size="18"></platform-icon></button>`;
    }

    _renderRowMeta(entity: EntityResponse) {
        const id = requireEntityId(entity);
        return html`
            ${this._entitiesMergeFirstId === id
                ? html`<span class="merge-mark" role="status">${this.t('entities_page.row_merge_marked')}</span>`
                : nothing}
            ${renderWorkItemLink('networkle', entity.entity_type === 'task' ? entity.work_item_id : null)}
        `;
    }

    _semanticIndexListIcon(entity: EntityResponse): TemplateResult | typeof nothing {
        const st = entity?.semantic_text_index_status;
        if (st !== 'pending_embedding' && st !== 'absent') return nothing;
        const shortKey = st === 'pending_embedding'
            ? 'entity_card.semantic_text_index_pending_short'
            : 'entity_card.semantic_text_index_absent_short';
        const tipKey = `${shortKey}_tooltip`;
        return html`
            <span
                class="semantic-index-icon semantic-index-icon--${st}"
                role="img"
                title=${this.t(tipKey)}
                aria-label=${this.t(tipKey)}
            >
                <platform-icon name="zap" size="18" ?filled=${true}></platform-icon>
            </span>
        `;
    }

    _entityRowClasses(id: string) {
        return [
            this._currentEntityId === id ? 'active' : '',
            this._selectedIds.has(id) ? 'selected' : '',
            this._mergeDragSourceId === id ? 'merge-drag-source' : '',
            this._mergeDropHoverId === id ? 'merge-drop-hover' : '',
        ].join(' ');
    }

    _renderEntityCard(entity: EntityResponse): TemplateResult {
        const typeConfig = this._entityTypeConfig(entity);
        const eid = requireEntityId(entity);
        const tags = Array.isArray(entity.tags) ? entity.tags.slice(0, 3) : [];
        return html`
            <article
                style=${styleMap({ '--entity-type-color': typeConfig.color })}
                class="entity-card-item ${this._entityRowClasses(eid)}"
                @dragover=${(e: DragEvent) => this._onMergeCardDragOver(e, eid)}
                @dragleave=${(e: DragEvent) => this._onMergeCardDragLeave(e, eid)}
                @drop=${(e: DragEvent) => this._onMergeCardDrop(e, eid)}
            >
                ${this._renderOpenEntity(entity)}
                <div class="card-header">
                    <div class="card-type-icon">
                        <platform-icon name="${typeConfig.icon}" size="18"></platform-icon>
                    </div>
                    <div class="card-header-main">
                        ${(() => {
                            const pct = searchScorePercent(entity);
                            if (pct === null) return nothing;
                            const matchLabel = typeof entity.match_type === 'string' && entity.match_type.length > 0
                                ? entity.match_type
                                : this._searchMode;
                            return html`
                                <div class="card-score" title=${matchLabel}>
                                    <div class="score-bar" style="width: ${Math.round(pct)}%"></div>
                                    <span class="score-label">${pct.toFixed(0)}%</span>
                                    <span class="match-type-badge">${matchLabel}</span>
                                </div>
                            `;
                        })()}
                        <h3 class="card-title">${entity.name}</h3>
                    </div>
                    ${this._semanticIndexListIcon(entity)}
                    ${this._renderRowCommands(entity)}
                </div>
                ${this._renderRowMeta(entity)}
                ${entity.description
                    ? html`<p class="card-description">${this._getLimitedText(entity.description)}</p>`
                    : nothing}

                ${tags.length > 0
                    ? html`
                        <platform-field type="array" mode="view" pill-embed .value=${tags}></platform-field>
                    `
                    : nothing}

                <div class="card-footer">
                    <span class="card-type-badge">
                        ${typeConfig.label}
                    </span>
                    <span class="card-meta">${this._formatDate(entity.created_at)}</span>
                </div>
            </article>
        `;
    }

    _renderEntityTableRow(entity: EntityResponse) {
        const typeConfig = this._entityTypeConfig(entity);
        const eid = requireEntityId(entity);
        return html`
            <tr
                style=${styleMap({ '--entity-type-color': typeConfig.color })}
                class=${this._entityRowClasses(eid)}
                @dragover=${(e: DragEvent) => this._onMergeCardDragOver(e, eid)}
                @dragleave=${(e: DragEvent) => this._onMergeCardDragLeave(e, eid)}
                @drop=${(e: DragEvent) => this._onMergeCardDrop(e, eid)}
            >
                <td class="table-col-actions">
                    ${this._renderOpenEntity(entity)}
                    ${this._renderRowCommands(entity)}
                </td>
                <td>
                    <div class="table-name-cell">
                        <span class="table-type-icon">
                            <platform-icon name="${typeConfig.icon}" size="20"></platform-icon>
                        </span>
                        <div class="table-name">
                            <span class="row-title">${entity.name}</span>
                            ${this._renderRowMeta(entity)}
                        </div>
                        ${this._semanticIndexListIcon(entity)}
                    </div>
                </td>
                <td>
                    <div class="table-description">${entity.description ? this._getLimitedText(entity.description, 120) : ''}</div>
                </td>
                <td>
                    <span class="table-type-badge">
                        ${typeConfig.label}
                    </span>
                </td>
                <td><span class="table-date">${this._formatDate(entity.created_at)}</span></td>
            </tr>
        `;
    }

    _renderEntitiesTable(items: readonly EntityResponse[]): TemplateResult {
        return html`
            <div class="entities-table-wrap">
                <table class="entities-table">
                    <thead>
                        <tr>
                            <th class="table-col-actions"></th>
                            <th class="table-col-name">${this.t('entities_page.table_name')}</th>
                            <th class="table-col-desc">${this.t('entities_page.table_description')}</th>
                            <th class="table-col-type">${this.t('entities_page.table_type')}</th>
                            <th class="table-col-date">${this.t('entities_page.table_created_at')}</th>
                        </tr>
                    </thead>
                    <tbody>
                        ${repeat(items, requireEntityId, entity => this._renderEntityTableRow(entity))}
                    </tbody>
                </table>
            </div>
        `;
    }

    _renderEmpty() {
        if (this._hasActiveFilters()) {
            return html`
                <platform-empty-state
                    icon="filter"
                    title=${this.t('entities.empty')}
                    hint=${this.t('entities_page.empty_filters_hint')}
                ></platform-empty-state>
            `;
        }
        return html`
            <platform-empty-state icon="import" hint=${this.t('import_wizard_cta.empty_entities_hint')}>
                <platform-button class="import-wizard-btn" density="compact" @click=${() => this._goToImportWizard()}>
                    <platform-icon name="import" size="18"></platform-icon>
                    ${this.t('import_wizard_cta.open_wizard')}
                </platform-button>
            </platform-empty-state>
        `;
    }

    override render(): TemplateResult {
        const namespace = this._currentNamespace();
        const items = this._entities.items;
        const loading = this._entities.loading;
        const loadingMore = this._entities.loadingMore;
        const listActive = !this._isMobile || this._mobileTab === 'list';
        const cardActive = !this._isMobile || this._mobileTab === 'card';
        const desktopDetailOpen = !this._isMobile && Boolean(this._currentEntityId);

        return html`
            ${this._renderPageHeader(items.length)}
            ${this._isMobile && this._currentEntityId ? html`
                <div class="mobile-tabs">
                    <platform-segmented-control density="dense" full-width
                        aria-label=${this.t('entities.title')} .value=${this._mobileTab}
                        .items=${[
                            { value: 'list', icon: 'list', label: this.t('entities_page.tab_list') },
                            { value: 'card', icon: 'folder', label: this.t('entities_page.tab_card') },
                        ]}
                        @change=${(event: CustomEvent<{ value: string }>) => this._onMobileTab(event.detail.value)}
                    ></platform-segmented-control>
                </div>
            ` : nothing}
            <div
                class="layout ${this._isMobile && cardActive ? 'layout--mobile-entity-detail' : ''}"
            >
                <section class="list-panel ${listActive ? 'mobile-active' : ''}" ?inert=${desktopDetailOpen}>
                    ${this._renderToolbar()}
                    ${this._renderListMenu(items)}
                    <div class="cards-scroll">
                        ${this._renderQuickFilters()}
                        ${namespace !== null ? html`
                            <networkle-reflect-ask class="reflect-ask-panel" namespace=${namespace}></networkle-reflect-ask>
                        ` : nothing}
                        ${loading ? html`<div class="list-overlay"><platform-spinner size="lg"></platform-spinner></div>` : nothing}
                        <div class="list-results" aria-busy=${String(loading)} ?inert=${loading}>
                            ${items.length === 0 && !loading
                                ? this._renderEmpty()
                                : html`
                                    ${this._viewMode === 'table'
                                        ? this._renderEntitiesTable(items)
                                        : html`
                                            <div class="cards-grid">
                                                ${repeat(items, requireEntityId, entity => this._renderEntityCard(entity))}
                                            </div>
                                        `}
                                    ${loadingMore
                                        ? html`<div class="loading-more"><platform-spinner></platform-spinner></div>`
                                        : nothing}
                                    <div class="scroll-sentinel"></div>
                                `}
                        </div>
                    </div>
                </section>

                ${desktopDetailOpen ? html`
                    <button class="detail-backdrop" type="button"
                        aria-label=${this.t('close', {}, 'common')}
                        @click=${this._closeEntityDetail}
                    ></button>
                ` : nothing}
                ${this._currentEntityId ? html`
                    <aside tabindex="-1" aria-label=${this.t('entities_page.tab_card')}
                        class="detail-panel ${cardActive ? 'mobile-active' : ''} ${desktopDetailOpen ? 'detail-panel--overlay' : ''}">
                        <networkle-entity-detail-page
                            embedded
                            .itemId=${this._currentEntityId}
                            @embedded-entity-removed=${this._onEmbeddedEntityRemoved}
                        ></networkle-entity-detail-page>
                    </aside>
                ` : nothing}
            </div>
        `;
    }
}

customElements.define('networkle-entities-page', NetworkleEntitiesPage);
