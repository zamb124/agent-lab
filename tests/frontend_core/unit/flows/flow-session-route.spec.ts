import { describe, expect, it } from 'vitest';
import { flowSessionRoute } from '../../../../apps/flows/ui/_helpers/flow-session-route.js';

describe('Opening a saved conversation', () => {
    it('uses the immutable branch even if another branch is open', () => {
        expect(flowSessionRoute({ flow_id: 'shop', branch_id: 'orders', session_id: 's1' })).toEqual({
            routeKey: 'flow_chat_branch_session',
            params: { flowId: 'shop', branchId: 'orders', sessionId: 's1' },
        });
        expect(flowSessionRoute({ flow_id: 'shop', branch_id: 'default', session_id: 's2' })).toEqual({
            routeKey: 'flow_chat_session',
            params: { flowId: 'shop', sessionId: 's2' },
        });
    });
    it('rejects incomplete records and never treats id as session_id', () => {
        expect(flowSessionRoute({ flow_id: 'shop', branch_id: 'default', id: 'other' })).toBeNull();
        expect(flowSessionRoute({ flow_id: 'shop', session_id: 's2' })).toBeNull();
        expect(flowSessionRoute({ branch_id: 'orders', session_id: 's1' })).toBeNull();
    });
});
