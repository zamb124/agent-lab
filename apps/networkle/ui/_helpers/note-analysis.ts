import type { OpController } from '@platform/lib/base/use-resource.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

/** The start operation is shared by the note and the analysis dialog, scoped by its request. */
export function analysisStartError(op: OpController, noteId: string): string {
    const payload = op.state.lastRequest?.payload;
    return isPlainRecord(payload) && payload.note_id === noteId ? op.error?.trim() ?? '' : '';
}

export function lastAnalysisError(note: unknown): string {
    if (!isPlainRecord(note) || !isPlainRecord(note.attributes)) return '';
    const msg = note.attributes.ai_analysis_last_error;
    return typeof msg === 'string' ? msg.trim() : '';
}
