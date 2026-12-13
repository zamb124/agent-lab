import { setViewport } from '@web/test-runner-commands';
import { elementUpdated, expect, fixture, fixtureCleanup, html, waitUntil } from '../helpers/render.js';
import { ensureTokensLoaded, qs, searchControl, shadow } from '../helpers/dom.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import '@platform/lib/components/flow-ui-workspace.js';

function key(target: Element, value: string, options: KeyboardEventInit = {}) {
    target.dispatchEvent(new KeyboardEvent('keydown', { key: value, bubbles: true, composed: true, ...options }));
}

describe('общая навигация по личным диалогам', () => {
    const fetchPage = window.fetch;
    const requests: { q: string; branch_id: string; flow_id: string; context_id: string }[] = [];

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        await setViewport({ width: 1180, height: 760 });
        requests.length = 0;
        const projects: { project_id: string; name: string }[] = [];
        let sequence = 0;
        window.fetch = async (input, init) => {
            const url = new URL(input instanceof Request ? input.url : input, location.origin);
            if (url.pathname.endsWith('/sessions/projects')) {
                if (typeof init?.body !== 'string') throw new Error('missing name');
                const project = { project_id: 'p1', name: JSON.parse(init.body).name };
                projects.push(project);
                return Response.json(project);
            }
            if (url.pathname.endsWith('/sessions/project-chats')) {
                if (typeof init?.body !== 'string') throw new Error('missing project');
                expect(JSON.parse(init.body)).to.deep.equal({ project_id: 'p1', flow_id: 'a' });
                return Response.json({ context_id: 'reserved-' + (++sequence) });
            }
            if (url.pathname.endsWith('/sessions/workspace')) {
                if (init?.method !== 'POST' || typeof init.body !== 'string') throw new Error('Expected workspace request');
                const request = JSON.parse(init.body);
                requests.push(request);
                if (request.context_id.startsWith('reserved-')) {
                    return Response.json({ projects, active_project_id: 'p1', sessions: { items: [], offset: 0, limit: 30, total: 0 } });
                }
                const items = ['Текущий проект', 'Обзор поставок'].map((text, index) => ({
                    user_id: 'me', flow_id: 'a', branch_id: 'test', session_id: 'a:c' + index,
                    context_id: 'c' + index, first_message: text, last_activity: '2026-12-13T10:00:00Z',
                    flow_name: 'Garden', project_id: null, match_task_id: request.q ? 'turn-1' : null, snippet: request.q ? 'поставки за декабрь' : null,
                })).filter(row => !request.q || row.context_id === 'c1');
                return Response.json({ projects, active_project_id: null, sessions: { items, offset: 0, limit: 30, total: items.length } });
            }
            if (url.pathname.endsWith('/interface')) return Response.json({
                flow_id: 'a', branch_id: 'test', flow_identity: { title: 'A', image_url: null },
                viewer: { can_interact: true, can_share: false, auth_mode: 'platform' },
                capabilities: { cancel: false, voice: false, files: false }, look: null,
                document: { start_page_id: 'p', pages: [{ page_id: 'p', title: 'A', blocks: [
                    { type: 'conversation', block_id: 'conversation', settings: {} },
                ] }] },
            });
            return fetchPage(input, init);
        };
    });

    afterEach(() => {
        window.fetch = fetchPage;
        fixtureCleanup();
    });

    async function openWorkspace() {
        const workspace = await fixture<HTMLElement>(html`
            <flow-ui-workspace user-id="me" locale="ru" style="width:1100px;height:720px">
                <platform-flow-ui base-url="/flows" flow-id="a" branch-id="test" display="page"></platform-flow-ui>
            </flow-ui-workspace>
        `);
        const panel = shadow(workspace);
        await waitUntil(() => panel.querySelectorAll('.session').length === 2, 'no sessions');
        return { workspace, panel };
    }

    it('создаёт проект, открывает новые диалоги в нём и возвращается к старым', async () => {
        const { panel } = await openWorkspace();
        qs<HTMLButtonElement>(panel, '.add').click();
        await waitUntil(() => !!panel.querySelector('.name'), 'project input');
        const field = qs(panel, '.name');
        field.dispatchEvent(new CustomEvent('change', { detail: { value: '  Портал  ' } }));
        await waitUntil(() => !panel.querySelector<HTMLButtonElement>('.save')?.disabled, 'save');
        qs<HTMLButtonElement>(panel, '.save').click();
        await waitUntil(() => panel.querySelector('.project[aria-pressed=true]')?.textContent?.trim() === 'Портал', 'selection');
        expect(panel.querySelectorAll('.session')).to.have.length(0);
        expect(requests.at(-1)?.context_id).to.equal('reserved-1');
        qs<HTMLElement>(panel, '[data-action=reset-context]').click();
        await waitUntil(() => requests.at(-1)?.context_id === 'reserved-2', 'new context in project');
        qs<HTMLButtonElement>(panel, '.project:last-child').click();
        await waitUntil(() => panel.querySelectorAll('.session').length === 2, 'old chats');
    });

    it('ищет по серверной истории и открывает результат с клавиатуры', async () => {
        const { workspace, panel } = await openWorkspace();
        expect(requests[0]).to.include({ flow_id: 'a', branch_id: 'test', q: '' });
        expect(requests[0]?.context_id).to.be.a('string').and.not.empty;
        expect(panel.querySelector('.folder')).to.equal(null);
        const selected: string[] = [];
        workspace.addEventListener('flow-ui-session-select', event => {
            if (event instanceof CustomEvent) selected.push(event.detail.session_id);
        });
        key(workspace, 'k', { code: 'KeyK', ctrlKey: true });
        const search = searchControl(qs(panel, 'platform-field'));
        if (!search) throw new Error('search field missing');
        await waitUntil(() => search.matches(':focus'), 'search not focused');
        search.value = 'ПОСТАВ';
        search.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true }));
        await waitUntil(() => panel.querySelectorAll('.session').length === 1, 'filter not applied');
        expect(requests.at(-1)?.q).to.equal('ПОСТАВ');
        key(search, 'Enter');
        expect(selected).to.deep.equal(['a:c1']);
        key(search, 'Escape');
        await elementUpdated(workspace);
        await waitUntil(() => panel.querySelectorAll('.session').length === 2, 'search not cleared');
        key(search, 'Escape');
        await elementUpdated(workspace);
        expect(panel.querySelector('aside')).to.equal(null);
    });
});
