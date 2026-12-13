import { isPlainRecord } from '../../events/payload.js';
import type { FlowUIStore } from './flow-ui-store.js';

export class PendingDecisions {
    constructor(
        private readonly store: FlowUIStore,
        private readonly baseUrl: string,
        private readonly credentials: RequestCredentials,
        private readonly headers: () => Promise<Record<string, string>>,
        private readonly unavailable: () => boolean,
    ) {}

    /** A decision belongs to this conversation. Do not turn a confirmation into another LLM request. */
    async decide(pendingId: string, decision: 'apply' | 'reject'): Promise<void> {
        const contextId = this.store.contextId;
        const viewer = this.store.interface?.viewer;
        const state = this.store.localState('decision:' + pendingId);
        if (state.status && state.status !== 'failed') return;
        state.status = 'sending';
        this.store.emitChange();
        try {
            if (!contextId || !isPlainRecord(viewer) || viewer.auth_mode !== 'platform' || this.unavailable()) {
                throw new Error('flow-ui: a company chat is required');
            }
            const base = this.baseUrl.replace(/\/+$/, '');
            const response = await fetch(`${base}/api/v1/lara/pending-actions/${decision}`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', ...(await this.headers()) },
                credentials: this.credentials,
                body: JSON.stringify({ context_id: contextId, pending_action_id: pendingId }),
            });
            if (!response.ok) throw new Error('flow-ui: decision HTTP ' + response.status);
            const receipt: unknown = await response.json();
            const expected = decision === 'apply' ? 'applied' : 'rejected';
            if (!isPlainRecord(receipt) || receipt.pending_action_id !== pendingId || receipt.status !== expected) {
                throw new Error('flow-ui: unexpected decision receipt');
            }
            state.status = expected;
        } catch (error) {
            state.status = 'failed';
            if (this.store.contextId === contextId) this.store.setError(error);
        } finally {
            this.store.emitChange();
        }
    }
}
