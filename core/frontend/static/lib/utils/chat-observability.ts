import { normalizeFlowUIBranchId } from '../a2a/a2a-codec.js';
import { isPlainRecord } from '../events/payload.js';
import { serviceObjectUrl } from './linked-objects.js';

export interface ChatObservation {
    kind: 'tracing' | 'logs';
    taskId: string;
    contextId: string;
}

export function canInspectChatResponse(settings: Record<string, unknown>, viewer: unknown): boolean {
    return settings.show_trace_actions === true || (isPlainRecord(viewer) && viewer.can_edit_flow === true);
}

export function chatObservationUrl(host: string, flowId: string, branchId: string, observation: ChatObservation): string {
    const branch = normalizeFlowUIBranchId(branchId);
    const session = serviceObjectUrl({
        kind: 'flow_session', flowId, branchId: branch === 'default' ? undefined : branch,
        id: `${flowId}:${observation.contextId}`,
    });
    // The local router may resolve a development port against tauri.localhost.
    // Only the signed-in platform owns the session.
    const { pathname } = new URL(session, host);
    const url = new URL(pathname, host);
    url.searchParams.set('inspect', observation.kind);
    url.searchParams.set('task_id', observation.taskId);
    return url.href;
}

export function takeChatObservation(params: URLSearchParams, contextId: string): ChatObservation | null {
    const kind = params.get('inspect');
    const taskId = params.get('task_id');
    if ((kind !== 'tracing' && kind !== 'logs') || !taskId?.trim()) return null;
    params.delete('inspect');
    params.delete('task_id');
    return { kind, taskId, contextId };
}
