/**
 * worktracker/work_item_* фабрики: имена, commandType, reducer, push merge.
 */

import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import {
    createWorktrackerWorkItemCountsAuthEffect,
    requireWorkItemMoveRecords,
    workItemAssignOp,
    workItemCountsOp,
    workItemCreateForm,
    workItemGetOp,
    workItemMoveOp,
    workItemsResource,
    worktrackerWorkItemFactories,
} from '@platform/lib/events/resources/work-items.resource.js';
import { buildCtx } from '../helpers/bus-fixtures.js';
import { resetFactories } from '../helpers/factory-fixtures.js';
import type { DispatchedRecord } from '../helpers/bus-fixtures.js';
import { testEvent } from '../helpers/bus-fixtures.js';

beforeEach(() => {
    resetFactories();
});
afterEach(() => {
    resetFactories();
});

const countsState = {
    busy: false,
    error: null,
    lastResult: null,
    lastRequestId: null,
    lastRequest: null,
    assigned_open_count: 0,
    queue_inbox_count: 0,
    total_open_count: 0,
    work_queue_ids: [],
};

describe('worktrackerWorkItemFactories', () => {
    it('после ошибки создания задачи сохраняет черновик и разрешает повторную отправку', () => {
        const form = workItemCreateForm;
        const initial = { title: 'Проверить маршрут', description: 'До пятницы' };
        const opened = form.reducer(form.slice.initial, testEvent(form.events.OPENED, { initial }));
        const submit = testEvent(form.events.SUBMIT_REQUESTED, null);
        const pending = form.reducer(opened, submit);
        expect(pending.submitting).toBe(true);
        const failed = form.reducer(pending, testEvent(workItemsResource.events.CREATE_FAILED, { message: 'timeout' }));
        expect(failed).toMatchObject({ open: true, submitting: false, draft: initial });
        const retry = form.reducer(failed, submit);
        expect(retry.submitting).toBe(true);
        expect(form.reducer(retry, testEvent(workItemsResource.events.CREATED, {})).submitting).toBe(false);
    });

    it('экспортирует фабрики владельца worktracker', () => {
        expect(worktrackerWorkItemFactories).toContain(workItemGetOp);
        expect(worktrackerWorkItemFactories).toContain(workItemCountsOp);
        expect(worktrackerWorkItemFactories).toContain(workItemsResource);
        expect(worktrackerWorkItemFactories).toContain(workItemMoveOp);
        expect(worktrackerWorkItemFactories).toContain(workItemAssignOp);
    });

    it('транспорт WS и commandType трёхсегментный', () => {
        expect(workItemGetOp.transport).toBe('ws');
        expect(workItemGetOp.commandType).toBe('worktracker/work_items/item_requested');
        expect(workItemMoveOp.commandType).toBe('worktracker/work_items/move_requested');
        expect(workItemAssignOp.commandType).toBe('worktracker/work_items/assign_requested');
        expect(workItemCountsOp.commandType).toBe('worktracker/work_items/mine_summary_requested');
        expect(workItemsResource.transport).toBe('ws');
    });
});

describe('workItemCountsOp', () => {
    it('extraReducer сохраняет счётчики из SUCCEEDED', () => {
        const next = workItemCountsOp.reducer(countsState, testEvent(workItemCountsOp.events.SUCCEEDED, {
                result: {
                    assigned_open_count: 2,
                    queue_inbox_count: 3,
                    work_queue_ids: ['q1', 'q2', '', 7],
                },
            }));
        expect(next.assigned_open_count).toBe(2);
        expect(next.queue_inbox_count).toBe(3);
        expect(next.total_open_count).toBe(5);
        expect(next.work_queue_ids).toEqual(['q1', 'q2']);
    });

    it('extraReducer: REQUESTED не трогает счётчики', () => {
        const requested = workItemCountsOp.reducer(countsState, testEvent(workItemCountsOp.events.REQUESTED, {}));
        expect(requested.assigned_open_count).toBe(0);
        expect(requested.queue_inbox_count).toBe(0);
        expect(requested.busy).toBe(true);
    });

    it('extraReducer бросает на битый result', () => {
        expect(() => workItemCountsOp.reducer(countsState, testEvent(workItemCountsOp.events.SUCCEEDED, { result: null }))).toThrow(/result must be object/);
        expect(() => workItemCountsOp.reducer(countsState, testEvent(workItemCountsOp.events.SUCCEEDED, { result: { assigned_open_count: 'x', queue_inbox_count: null } }))).toThrow(/required numbers/);
    });
});

describe('workItemsResource', () => {
    function workItem(id: string, title: string) {
        return {
            work_item_id: id,
            company_id: 'c-1',
            title,
            created_by: { kind: 'user', user_id: 'u-1' },
            created_at: '2026-01-01T00:00:00Z',
            updated_at: '2026-01-01T00:00:00Z',
        };
    }

    it('does not let a delayed response overwrite a newer moved event', () => {
        const earlier = { ...workItem('wi-1', 'B'), state: 'in_progress' };
        const latest = { ...earlier, state: 'blocked', updated_at: '2026-01-01T00:00:01Z' };
        const moved = workItemsResource.reducer(workItemsResource.slice.initial,
            testEvent('worktracker/work_item/moved', { work_item: latest }));
        const afterReply = workItemsResource.reducer(moved, testEvent(workItemMoveOp.events.SUCCEEDED, { result: earlier }));
        expect(afterReply.byId['wi-1']?.state).toBe('blocked');
        expect(afterReply.items).toEqual([latest]);
    });

    it('push created/updated мержит work_item в items и byId', () => {
        const initial = workItemsResource.slice.initial;
        const created = workItemsResource.reducer(initial,
            testEvent('worktracker/work_item/created', { work_item: workItem('wi-1', 'A') }));
        expect(created.items).toEqual([workItem('wi-1', 'A')]);
        expect(created.byId['wi-1']?.title).toBe('A');

        const updated = workItemsResource.reducer(created,
            testEvent('worktracker/work_item/updated', { work_item: workItem('wi-1', 'B') }));
        expect(updated.items).toEqual([workItem('wi-1', 'B')]);
        expect(updated.byId['wi-1']?.title).toBe('B');
    });

    it('push без валидного work_item не меняет state', () => {
        const initial = workItemsResource.slice.initial;
        expect(
            workItemsResource.reducer(initial,
                testEvent('worktracker/work_item/moved', null)),
        ).toBe(initial);
        expect(
            workItemsResource.reducer(initial,
                testEvent('worktracker/work_item/completed', { work_item: { title: 'no-id' } })),
        ).toBe(initial);
        expect(
            workItemsResource.reducer(initial,
                testEvent('other/event', { work_item: { work_item_id: 'x' } })),
        ).toBe(initial);
    });
});

describe('createWorktrackerWorkItemCountsAuthEffect', () => {
    it('игнорирует чужие события', () => {
        const dispatched: DispatchedRecord[] = [];
        createWorktrackerWorkItemCountsAuthEffect()(
            testEvent('other/event', {}),
            buildCtx(() => ({}), dispatched),
        );
        expect(dispatched).toEqual([]);
    });
});

describe('workItemMoveOp intent', () => {
    it('stores the target until the matching failure and ignores a late answer', () => {
        const requested = testEvent(workItemMoveOp.events.REQUESTED, { work_item_id: 'w1', state: 'in_progress' });
        const pending = workItemMoveOp.reducer(undefined, requested);
        expect(requireWorkItemMoveRecords(pending).pendingMoves.w1?.state).toBe('in_progress');
        expect(requireWorkItemMoveRecords(pending).pendingMoves.w1?.requestId).toBe(requested.id);

        const again = testEvent(workItemMoveOp.events.REQUESTED, { work_item_id: 'w1', state: 'done' });
        again.id = 'id_move_again';
        const replaced = workItemMoveOp.reducer(pending, again);
        expect(requireWorkItemMoveRecords(replaced).pendingMoves.w1?.state).toBe('done');
        expect(requireWorkItemMoveRecords(replaced).pendingMoves.w1?.requestId).toBe(again.id);

        const lateFailure = testEvent(workItemMoveOp.events.FAILED, { message: 'old failure' });
        lateFailure.meta.causation_id = requested.id;
        const kept = workItemMoveOp.reducer(replaced, lateFailure);
        expect(requireWorkItemMoveRecords(kept).pendingMoves.w1?.requestId).toBe(again.id);
        expect(requireWorkItemMoveRecords(kept).moveErrors.w1).toBeUndefined();

        const lateSuccess = testEvent(workItemMoveOp.events.SUCCEEDED, { result: { work_item_id: 'w1' } });
        lateSuccess.meta.causation_id = requested.id;
        const stillPending = workItemMoveOp.reducer(kept, lateSuccess);
        expect(requireWorkItemMoveRecords(stillPending).pendingMoves.w1?.requestId).toBe(again.id);

        const failed = testEvent(workItemMoveOp.events.FAILED, { message: 'column is full' });
        failed.meta.causation_id = again.id;
        const returned = requireWorkItemMoveRecords(workItemMoveOp.reducer(stillPending, failed));
        expect(returned.pendingMoves.w1).toBeUndefined();
        expect(returned.moveErrors.w1?.message).toBe('column is full');
        expect(returned.moveErrors.w1?.requestId).toBe(again.id);
    });

    it('retires only the confirmed move before a later external state change', () => {
        const first = testEvent(workItemMoveOp.events.REQUESTED, { work_item_id: 'w1', state: 'in_progress' });
        const second = testEvent(workItemMoveOp.events.REQUESTED, { work_item_id: 'w2', state: 'done' });
        second.id = 'second-move';
        const both = workItemMoveOp.reducer(workItemMoveOp.reducer(undefined, first), second);
        const success = testEvent(workItemMoveOp.events.SUCCEEDED, { result: { work_item_id: 'w1', state: 'in_progress' } });
        success.meta.causation_id = first.id;
        const confirmed = workItemMoveOp.reducer(both, success);
        const duplicate = workItemMoveOp.reducer(confirmed, success);
        const moves = requireWorkItemMoveRecords(duplicate);
        expect(moves.pendingMoves.w1).toBeUndefined();
        expect(moves.pendingMoves.w2?.requestId).toBe(second.id);
    });

    it('keeps a column target separate from state, including when both are supplied', () => {
        for (const state of [undefined, 'open']) {
            const request = testEvent(workItemMoveOp.events.REQUESTED, { work_item_id: 'w1', board_column_id: 'col', state });
            const pending = workItemMoveOp.reducer(undefined, request);
            expect(requireWorkItemMoveRecords(pending).pendingMoves.w1).toEqual({
                boardColumnId: 'col', requestId: request.id,
            });
            const rejected = testEvent(workItemMoveOp.events.FAILED, { message: 'Denied' });
            rejected.meta.causation_id = request.id;
            const after = requireWorkItemMoveRecords(workItemMoveOp.reducer(pending, rejected));
            expect(after.pendingMoves).toEqual({});
            expect(after.moveErrors.w1?.message).toBe('Denied');
        }
    });
});
