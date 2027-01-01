import type { ClientToolResultItem } from '@platform/lib/a2a/contract.gen.js';
import type { DraftChange } from '@platform/lib/components/platform-draft-review.js';

export async function reviewDraft(
    revision: object, tool_call_id: string, changes: readonly DraftChange[], signal: AbortSignal,
): Promise<ClientToolResultItem | null> {
    const { reviewChanges } = await import('@platform/lib/components/platform-draft-review.js');
    const decision = await reviewChanges(revision, changes, signal);
    if (decision === 'stale') throw new Error('Draft changed during review. Nothing applied.');
    if (decision === 'accepted' && !signal.aborted) return null;
    return { tool_call_id, outcome: decision === 'rejected' ? 'rejected' : 'cancelled', output: '' };
}
