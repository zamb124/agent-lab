/**
 * «Характер памяти» (agent_memory_disposition) из `NamespaceNetworkleSettings`:
 * скептицизм, строгость цитат и многословность reflect-ответов пространства.
 */

import { isPlainRecord } from '@platform/lib/events/payload.js';

export type MemorySkepticism = 'low' | 'medium' | 'high';
export type MemoryCitationStrictness = 'relaxed' | 'strict';
export type MemoryAnswerVerbosity = 'concise' | 'standard' | 'detailed';

export interface MemoryDispositionDraft {
    skepticism: MemorySkepticism;
    citationStrictness: MemoryCitationStrictness;
    answerVerbosity: MemoryAnswerVerbosity;
}

const SKEPTICISM_VALUES: readonly string[] = ['low', 'medium', 'high'];
const STRICTNESS_VALUES: readonly string[] = ['relaxed', 'strict'];
const VERBOSITY_VALUES: readonly string[] = ['concise', 'standard', 'detailed'];

export function parseMemoryDispositionFromNetworkleSettings(
    cs: Record<string, unknown> | null | undefined,
): MemoryDispositionDraft {
    const result: MemoryDispositionDraft = {
        skepticism: 'medium',
        citationStrictness: 'strict',
        answerVerbosity: 'standard',
    };
    if (!isPlainRecord(cs)) {
        return result;
    }
    const disposition = cs.agent_memory_disposition;
    if (!isPlainRecord(disposition)) {
        return result;
    }
    if (typeof disposition.skepticism === 'string' && SKEPTICISM_VALUES.includes(disposition.skepticism)) {
        result.skepticism = disposition.skepticism as MemorySkepticism;
    }
    if (typeof disposition.citation_strictness === 'string' && STRICTNESS_VALUES.includes(disposition.citation_strictness)) {
        result.citationStrictness = disposition.citation_strictness as MemoryCitationStrictness;
    }
    if (typeof disposition.answer_verbosity === 'string' && VERBOSITY_VALUES.includes(disposition.answer_verbosity)) {
        result.answerVerbosity = disposition.answer_verbosity as MemoryAnswerVerbosity;
    }
    return result;
}

export function buildMemoryDispositionPayload(draft: MemoryDispositionDraft): Record<string, string> {
    return {
        skepticism: draft.skepticism,
        citation_strictness: draft.citationStrictness,
        answer_verbosity: draft.answerVerbosity,
    };
}
