/** Both cold launches and in-app switches must preserve the branch of a session. */
export function chatSessionRoute(flowId: string, branchId: string, sessionId: string) {
    if (branchId !== 'default') {
        return { route: 'flow_chat_branch_session', params: { flowId, branchId, sessionId } };
    }
    return { route: 'flow_chat_session', params: { flowId, sessionId } };
}
