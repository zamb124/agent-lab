import { isPlainRecord } from '@platform/lib/events/payload.js';

export interface EmployeeFeedback {
    id: string;
    code: 'billing_balance_blocked' | 'billing_limit_exceeded';
}

export function employeeFeedback(payload: Uint8Array, sid: string): EmployeeFeedback | undefined {
    if (!sid || payload.length > 256) return;
    try {
        const value: unknown = JSON.parse(new TextDecoder().decode(payload));
        if (isPlainRecord(value) && value.to === sid && typeof value.id === 'string'
            && /^[0-9a-f]{32}$/.test(value.id)
            && (value.code === 'billing_balance_blocked' || value.code === 'billing_limit_exceeded')) {
            return {id: value.id, code: value.code};
        }
    } catch (error) {
        if (!(error instanceof SyntaxError)) throw error;
    }
}

export interface EmployeeState {
    billingError: EmployeeFeedback['code'] | undefined;
    takingNote: boolean;
    notesId: string | undefined;
    notesCount: number;
    createdCount: number;
    replyId: string | undefined;
    requesterSid: string | undefined;
    phase: string;
    speaker: string;
}

export function employeeState(
    metadata: string | undefined, callId: string, feedback?: EmployeeFeedback,
): EmployeeState | null {
    if (!metadata?.startsWith('{')) return null;
    try {
        const value: unknown = JSON.parse(metadata);
        if (isPlainRecord(value) && value.kind === 'flow_employee' && value.call_id === callId
            && typeof value.phase === 'string' && typeof value.speaker === 'string') {
            return {
                phase: value.phase, speaker: value.speaker,
                billingError: feedback && feedback.id === value.failure_id
                    && (value.phase === 'failed' || value.phase === 'undelivered') ? feedback.code : undefined,
                takingNote: value.taking_note === true,
                createdCount: typeof value.created_count === 'number' && Number.isSafeInteger(value.created_count)
                    && value.created_count > 0 ? value.created_count : 0,
                notesCount: typeof value.notes_count === 'number' ? value.notes_count : 0,
                notesId: typeof value.notes_id === 'string' ? value.notes_id : undefined,
                replyId: typeof value.reply_id === 'string' ? value.reply_id : undefined,
                requesterSid: typeof value.requester_sid === 'string' ? value.requester_sid : undefined,
            };
        }
    } catch (error) {
        if (!(error instanceof SyntaxError)) throw error;
    }
    return null;
}
