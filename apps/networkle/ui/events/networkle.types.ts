/**
 * Типы контроллеров и slice NETWORKLE UI.
 *
 * Динамические actions фабрик (`useSlice`/`useOp`/`useResource`) видны на
 * контроллере только через index-signature — здесь типизированные
 * интерфейсы контроллеров и shape slice'ов, чтобы компоненты не
 * размножали `Record<string, unknown>`-касты.
 */

import type {
    OpController,
    ResourceController,
    SliceController,
} from '@platform/lib/base/use-resource.js';
import type {
    ResourceCollectionSlice,
    ResourceItem,
} from '@platform/lib/events/factories/resource-collection.js';

export type NetworkleAction = (payload?: unknown) => void;

/** Элементы networkle-ресурсов (сущность/заметка/связь) — свободная форма payload. */
export type NetworkleItem = ResourceItem;

// ============================================================================
// networkle/graph_ui (graph-ui.resource.ts)
// ============================================================================

export type GraphMobilePanel = 'search' | 'timeline' | 'info' | 'tools';

export interface NetworkleGraphUiSlice extends Record<string, unknown> {
    panels: Readonly<Record<string, boolean>>;
    timelineSeeded: boolean;
    mobilePanel: GraphMobilePanel | null;
    mobileFit: boolean;
}


// ============================================================================
// networkle/graph_view (graph-view.resource.ts)
// ============================================================================

export interface NetworkleGraphViewSelection {
    nodeId: string | null;
    edgeId: string | null;
}

export interface NetworkleGraphViewSearchInput {
    query: string;
    mode: string;
    minScore: number;
}

export interface NetworkleGraphViewSlice extends Record<string, unknown> {
    viewMode: string;
    maxDepth: number;
    displayDepth: number;
    selection: NetworkleGraphViewSelection;
    searchInput: NetworkleGraphViewSearchInput;
}


// ============================================================================
// networkle/daily_notes_ui (daily-notes-ui.resource.ts)
// ============================================================================

export interface NetworkleDateRange {
    from: string;
    to: string;
}

export interface JournalPosition {
    scope: string;
    noteId: string;
    scrollTop: number;
}

export interface NetworkleDailyNotesUiSlice extends Record<string, unknown> {
    range: NetworkleDateRange;
    position: JournalPosition | null;
}


// ============================================================================
// networkle/note_compose (note-compose.resource.ts)
// ============================================================================

export interface NetworkleNoteComposeSlice extends Record<string, unknown> {
    seed: { draftId: string; title: string; description: string } | null;
}


// ============================================================================
// Общие alias для `useOp`/`useResource` без специальных actions.
// ============================================================================

export type NetworkleCollectionSlice = ResourceCollectionSlice;
