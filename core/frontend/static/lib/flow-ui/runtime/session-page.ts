import { isPlainRecord } from '../../events/payload.js';
import type { ChatProjectInfo, ChatSessionRow } from '../../events/wire/flows.gen.js';

export type ChatSession = ChatSessionRow;
export type ChatProject = ChatProjectInfo;

interface SessionScope {
    userId: string;
    flowId: string;
    branchId: string;
    offset: number;
    query: string;
}

export function readProject(body: unknown): ChatProject {
    if (!isPlainRecord(body) || typeof body.project_id !== 'string' || !body.project_id
        || typeof body.name !== 'string' || !body.name.trim()) throw new Error('flow-ui: invalid project');
    return { project_id: body.project_id, name: body.name };
}

export function readSessionPage(body: unknown, scope: SessionScope) {
    if (!isPlainRecord(body) || !Array.isArray(body.projects) || !isPlainRecord(body.sessions)) {
        throw new Error('flow-ui: invalid workspace');
    }
    const projects = body.projects.map(readProject);
    const valid = (id: unknown): id is string | null => id === null || projects.some(p => p.project_id === id);
    const active = body.active_project_id;
    const page = body.sessions;
    if (!valid(active) || !Array.isArray(page.items) || page.offset !== scope.offset
        || typeof page.limit !== 'number' || !Number.isInteger(page.limit) || page.limit < 1
        || typeof page.total !== 'number' || !Number.isInteger(page.total) || page.total < 0) {
        throw new Error('flow-ui: invalid sessions page');
    }
    const items = page.items.map((item: unknown): ChatSession => {
        if (!isPlainRecord(item) || item.user_id !== scope.userId || !valid(item.project_id)
            || typeof item.flow_id !== 'string' || typeof item.flow_name !== 'string' || typeof item.branch_id !== 'string'
            || (!scope.query && (item.project_id !== active || (active === null &&
                (item.flow_id !== scope.flowId || item.branch_id !== scope.branchId))))
            || typeof item.context_id !== 'string' || !item.context_id.trim()
            || item.session_id !== `${item.flow_id}:${item.context_id}`
            || (item.match_task_id !== null && typeof item.match_task_id !== 'string')
            || (item.snippet !== null && typeof item.snippet !== 'string')
            || (item.first_message !== null && typeof item.first_message !== 'string')
            || typeof item.last_activity !== 'string' || !Number.isFinite(Date.parse(item.last_activity))) {
            throw new Error('flow-ui: invalid session for current scope');
        }
        return {
            session_id: item.session_id, flow_id: item.flow_id, user_id: item.user_id, flow_name: item.flow_name,
            branch_id: item.branch_id, context_id: item.context_id, project_id: item.project_id,
            first_message: item.first_message, last_activity: item.last_activity, snippet: item.snippet, match_task_id: item.match_task_id,
        };
    });
    const next = scope.offset + page.limit;
    return { projects, active, items, next: next < page.total ? next : null, total: page.total };
}

export class SessionCatalog {
    constructor(
        private readonly target: { baseUrl: string; embedId: string; flowId: string; branchId: string },
        private readonly credentials: RequestCredentials,
        private readonly _headers: () => Promise<Record<string, string>>,
        private readonly contextId: string | null,
    ) {}

    private async _sessions(path: string, data: Record<string, unknown>, signal: AbortSignal): Promise<unknown> {
        const { baseUrl, embedId, flowId } = this.target;
        if (embedId || !flowId) throw new Error('flow-ui: personal session scope required');
        const response = await fetch(`${baseUrl.replace(/\/$/, '')}/api/v1/sessions/${path}`, {
            method: 'POST', signal, credentials: this.credentials, body: JSON.stringify(data),
            headers: { 'Content-Type': 'application/json', ...(await this._headers()) },
        });
        if (!response.ok) throw new Error(`flow-ui: sessions HTTP ${response.status}`);
        return response.json();
    }

    async listSessions(userId: string, query: string, offset: number, signal: AbortSignal) {
        const { flowId, branchId } = this.target;
        if (!userId || !this.contextId) throw new Error('flow-ui: missing personal context');
        const data = { flow_id: flowId, branch_id: branchId, context_id: this.contextId, q: query, offset };
        return readSessionPage(await this._sessions('workspace', data, signal), { userId, flowId, branchId, query, offset });
    }

    async createProject(name: string, signal: AbortSignal) {
        return readProject(await this._sessions('projects', { name }, signal));
    }

    async projectContext(projectId: string, signal: AbortSignal) {
        const data = { project_id: projectId, flow_id: this.target.flowId };
        const result = await this._sessions('project-chats', data, signal);
        if (!isPlainRecord(result) || typeof result.context_id !== 'string' || !result.context_id) throw new Error('flow-ui: invalid context');
        return result.context_id;
    }
}
