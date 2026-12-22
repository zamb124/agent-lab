import { describe, expect, it } from 'vitest';
import { readSessionPage, SessionCatalog } from '@platform/lib/flow-ui/runtime/session-page.js';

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

    it('сохраняет активную папку A при просмотре B и диалогов без проекта', () => {
        const projects = [
            { project_id: 'a', name: 'Основной' },
            { project_id: 'b', name: 'Архив', archived: true, revision: 3 },
        ];
        const response = { ...workspace, projects, active_project_id: 'a' };
        const archive = { ...response, sessions: { ...page, items: [{ ...session, project_id: 'b' }] } };
        expect(readSessionPage(archive, { ...scope, browse: 'b' }).active).toBe('a');
        expect(readSessionPage(response, { ...scope, browse: null }).active).toBe('a');
        expect(() => readSessionPage(response, { ...scope, browse: 'b' })).toThrow();
        expect(() => readSessionPage({ ...response, active_project_id: undefined }, scope)).toThrow();
    });

    it.each([{ archived: 'false' }, { revision: 0 }, { revision: 1.5 }])('отклоняет неверную версию проекта %o', state => {
        const projects = [{ project_id: 'a', name: 'Основной', ...state }];
        expect(() => readSessionPage({ ...workspace, projects }, scope)).toThrow();
    });

    it('не запрашивает личный каталог и не меняет проекты из Embed', async () => {
        const target = { baseUrl: '/flows', embedId: 'guest', flowId: 'a', branchId: 'default' };
        let accessed = false;
        const catalog = new SessionCatalog(target, 'omit', async () => {
            accessed = true;
            return {};
        }, 'context');
        const { signal } = new AbortController();
        for (const request of [
            catalog.listSessions('user', 'история', 0, signal),
            catalog.createProject('Работа', signal),
            catalog.changeProject({ action: 'archive', project_id: 'a', revision: 1 }, signal),
            catalog.projectContext('a', signal),
        ]) await expect(request).rejects.toThrow('personal session scope required');
        expect(accessed).toBe(false);
    });

    it.each([
        ['user_id', 'other'], ['flow_id', 'other'], ['branch_id', 'other'],
        ['last_activity', '2026-12-13T12:00:00+00:00'], ['last_activity', '2026-12-13T12:00:00'],
        ['last_activity', '2026-12-13T13:00:00+01:00'], ['last_activity', 0],
        ['project_id', 'unknown'], ['session_id', 'f:other'], ['last_activity', 'invalid'],
    ] as const)('отклоняет несовместимое поле %s = %s', (field, value) => {
        const item = { ...session, [field]: value };
        expect(() => readSessionPage({ ...workspace, sessions: { ...page, items: [item] } }, scope)).toThrow();
    });
});
