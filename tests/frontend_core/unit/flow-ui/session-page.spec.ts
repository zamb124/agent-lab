import { describe, expect, it } from 'vitest';
import { readSessionPage } from '@platform/lib/flow-ui/runtime/session-page.js';

const scope = { flowId: 'f', userId: 'user', branchId: 'main', offset: 30, query: '' };
const session = {
    flow_id: 'f', user_id: 'user', branch_id: 'main', context_id: 'c',
    session_id: 'f:c', last_activity: '2026-12-13T12:00:00Z', first_message: null,
    project_id: null, flow_name: 'Garden', match_task_id: null, snippet: null,
};
const page = { total: 61, limit: 30, offset: 30, items: [session] };

const workspace = { projects: [], active_project_id: null, sessions: page };

describe('каталог личных диалогов', () => {
    it('проецирует только поля навигации и двигается по серверному окну', () => {
        const response = { ...page, items: [{ ...session, metadata: { payload: 'private' } }] };
        expect(readSessionPage({ ...workspace, sessions: response }, scope)).toEqual({ projects: [], active: null, items: [session], next: 60, total: 61 });
        expect(readSessionPage({ ...workspace, sessions: { ...page, total: 60 } }, scope).next).toBeNull();
    });

    it('возвращает найденный фрагмент из другого проекта только при поиске', () => {
        const item = { ...session, project_id: 'garden', snippet: 'Северная теплица' };
        const response = {
            projects: [{ project_id: 'garden', name: 'Сад' }], active_project_id: null,
            sessions: { ...page, items: [item] },
        };
        expect(() => readSessionPage(response, scope)).toThrow();
        expect(readSessionPage(response, { ...scope, query: 'теплица' }).items).toEqual([item]);
        expect(readSessionPage({ ...response, active_project_id: 'garden' }, scope).active).toBe('garden');
    });

    it.each([
        { user_id: 'other' }, { flow_id: 'other' }, { branch_id: 'other' },
        { project_id: 'unknown' }, { session_id: 'f:other' }, { last_activity: 'invalid' },
    ])('отклоняет несовместимую строку %o', change => {
        expect(() => readSessionPage({ ...workspace, sessions: { ...page, items: [{ ...session, ...change }] } }, scope)).toThrow();
    });
});
