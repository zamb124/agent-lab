import { asString, isPlainObject } from './flows-resolvers.js';

type SessionRoute =
    | { routeKey: 'flow_chat_session'; params: { flowId: string; sessionId: string } }
    | { routeKey: 'flow_chat_branch_session'; params: { flowId: string; branchId: string; sessionId: string } };

/** SessionConfig fixes all three identifiers at creation. Filters never identify a conversation. */
export function flowSessionRoute(session: unknown): SessionRoute | null {
    if (!isPlainObject(session)) return null;
    const flowId = asString(session.flow_id).trim();
    const sessionId = asString(session.session_id).trim();
    const branchId = asString(session.branch_id).trim();
    if (!flowId || !sessionId || !branchId) return null;
    if (branchId === 'default' || branchId === 'base') {
        return { routeKey: 'flow_chat_session', params: { flowId, sessionId } };
    }
    return { routeKey: 'flow_chat_branch_session', params: { flowId, branchId, sessionId } };
}
