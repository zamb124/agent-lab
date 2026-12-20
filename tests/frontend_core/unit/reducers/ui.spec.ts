import { describe, it, expect } from 'vitest';
import { uiReducer, initialUiState, uiSlice } from '@platform/lib/events/reducers/ui.js';
import { CoreEvents } from '@platform/lib/events/contract.js';

import { testEvent as ev } from '../../helpers/bus-fixtures.js';

describe('uiReducer', () => {
    it('initial: sidebar collapsed=false', () => {
        expect(initialUiState.sidebar).toEqual({ collapsed: false });
        expect(initialUiState.documents.reloadTick).toBe(0);
        expect(uiSlice.initial).toBe(initialUiState);
    });

    it('UI_SIDEBAR_COLLAPSE_CHANGED', () => {
        const next = uiReducer(initialUiState, ev(CoreEvents.UI_SIDEBAR_COLLAPSE_CHANGED, { collapsed: true }));
        expect(next.sidebar.collapsed).toBe(true);
        expect(uiReducer(next, ev(CoreEvents.UI_SIDEBAR_COLLAPSE_CHANGED, { collapsed: true }))).toBe(next);
        expect(uiReducer(next, ev(CoreEvents.UI_SIDEBAR_COLLAPSE_CHANGED, { collapsed: false }))).toEqual(initialUiState);
    });

    it('UI_NAMESPACE_CHANGED обновляет selection по company_id', () => {
        const next = uiReducer(initialUiState, ev(CoreEvents.UI_NAMESPACE_CHANGED, { company_id: 'c1', selection: 'public' }));
        expect(next.namespace.selectionByCompany.c1).toBe('public');
    });

    it('UI_NAMESPACE_CHANGED без company_id — no-op', () => {
        const next = uiReducer(initialUiState, ev(CoreEvents.UI_NAMESPACE_CHANGED, { selection: 'all' }));
        expect(next).toBe(initialUiState);
    });

    it('UI_DOCUMENTS_RELOAD_REQUESTED инкрементирует reloadTick', () => {
        const a = uiReducer(initialUiState, ev(CoreEvents.UI_DOCUMENTS_RELOAD_REQUESTED));
        expect(a.documents.reloadTick).toBe(1);
        const b = uiReducer(a, ev(CoreEvents.UI_DOCUMENTS_RELOAD_REQUESTED));
        expect(b.documents.reloadTick).toBe(2);
    });
});
