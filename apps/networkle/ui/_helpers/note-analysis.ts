import { css, html, nothing } from 'lit';
import { providerSettingsPath } from '@platform/lib/components/llm/model-choice.js';
import { renderContextProgress } from '@platform/lib/components/llm/context-progress.js';
import type { OpController } from '@platform/lib/base/use-resource.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

/** The start operation is shared by the note and the analysis dialog, scoped by its request. */
export function analysisStartError(op: OpController, noteId: string): string {
    const payload = op.state.lastRequest?.payload;
    return isPlainRecord(payload) && payload.note_id === noteId ? op.error?.trim() ?? '' : '';
}

const analysisCodes = new Set([
    'call_limit', 'whole_limit', 'no_progress', 'record_limit', 'changed', 'unknown_window', 'input_limit',
    'output_limit', 'output_record', 'output_calls', 'output_whole', 'unavailable',
]);
const analysisStages = new Set([
    'reading_attachments', 'summarizing', 'preparing', 'analyzing', 'waiting_ai', 'document_parts',
    'processing_results', 'deduplicating', 'building_draft', 'applying', 'linking',
]);

type Translate = (key: string) => string;

export function renderAnalysisProgress(task: Record<string, unknown> | null, t: Translate, fallback?: string) {
    const stage = task?.stage;
    let label = typeof stage === 'string' && analysisStages.has(stage)
        ? t(`note_view.stage_${stage}`) : fallback || t('note_view.summary_progress_stage_fallback');
    const parts = isPlainRecord(task?.payload) ? task.payload.completed_parts : null;
    if (stage === 'document_parts' && typeof parts === 'number' && parts > 0) {
        label += ` · ${t('note_view.analysis_parts_done')} ${parts}`;
    }
    const percent = typeof task?.progress_pct === 'number' && stage !== 'document_parts'
        ? Math.max(0, Math.min(100, task.progress_pct)) : 0;
    return renderContextProgress(label, percent || undefined);
}

export const analysisNoticeStyles = css`
    .analysis-notice {
        display: flex;
        align-items: flex-start;
        grid-column: 1 / -1;
        gap: var(--space-2);
        padding: var(--space-3);
        min-width: 0;
        border: 1px solid color-mix(in srgb, var(--warning) 30%, transparent);
        border-radius: var(--radius-md);
        background: color-mix(in srgb, var(--warning) 8%, transparent);
        color: var(--text-secondary);
        font-size: var(--text-sm);
        line-height: 1.5;
        overflow-wrap: anywhere;
    }
    .analysis-notice platform-icon { flex: none; margin-block-start: 2px; color: var(--warning); }
    .analysis-notice strong { color: var(--text-primary); font-weight: var(--font-semibold); }
    .analysis-notice.compact {
        display: inline-flex;
        padding: var(--space-1) var(--space-2);
        font-size: var(--text-xs);
        margin-top: var(--space-2);
    }
    .analysis-settings {
        position: relative;
        display: inline-flex;
        align-items: center;
        gap: var(--space-1);
        color: var(--accent);
        font-size: var(--text-sm);
        font-weight: var(--font-medium);
        text-underline-offset: .2em;
    }
    .analysis-settings:focus-visible { outline: 2px solid currentColor; outline-offset: 3px; }
`;

export function analysisSettingsLink(t: Translate) {
    return html`<a class="analysis-settings" href=${providerSettingsPath('llm_chat')}
        target="_blank" rel="noopener noreferrer">${t('note_view.analysis_settings')}<span aria-hidden="true">↗</span></a>`;
}

export function renderAnalysisNotice(note: unknown, t: Translate, compact = false) {
    if (!isPlainRecord(note) || !isPlainRecord(note.attributes) || storedFailure(note)) return nothing;
    const info = note.attributes.ai_analysis_processing;
    if (!isPlainRecord(info) || typeof info.parts !== 'number' || !Number.isSafeInteger(info.parts)
        || info.parts < 2 || (info.reason !== 'input' && info.reason !== 'output')) return nothing;
    const title = t('note_view.analysis_split');
    const detail = t(`note_view.analysis_split_${info.reason}`);
    return html`<aside class=${compact ? 'analysis-notice compact' : 'analysis-notice'}
        aria-label=${title} title=${compact ? detail : nothing}>
        <platform-icon name="info" size=${compact ? 14 : 18} aria-hidden="true"></platform-icon>
        <div><strong>${title}</strong>${compact ? nothing : html`
            <div>${detail} ${analysisSettingsLink(t)}</div>`}</div>
    </aside>`;
}

function storedFailure(note: unknown): unknown {
    return isPlainRecord(note) && isPlainRecord(note.attributes) ? note.attributes.ai_analysis_last_error : null;
}

export function analysisSelection(note: unknown, key: 'extract_entity_types' | 'extract_relationship_types'): string[] | null {
    const failure = storedFailure(note);
    if (!isPlainRecord(failure)) return null;
    const ids = failure[key];
    return Array.isArray(ids) ? ids.filter((id): id is string => typeof id === 'string') : null;
}

export function analysisFailureCode(note: unknown): string {
    const failure = storedFailure(note);
    if (!isPlainRecord(failure)) return '';
    return typeof failure.code === 'string' && analysisCodes.has(failure.code) ? failure.code : 'unavailable';
}

export function lastAnalysisError(note: unknown, t: Translate): string {
    const failure = storedFailure(note);
    if (typeof failure === 'string') return failure.trim();
    const code = analysisFailureCode(note);
    return code ? t(`note_view.analysis_${code}`) : '';
}

export function activeNoteAnalysis(tasks: readonly Record<string, unknown>[], noteId: string) {
    return tasks.find(task => (task.status === 'running' || task.status === 'pending')
        && (!task.task_type || task.task_type === 'note_analyze')
        && isPlainRecord(task.payload) && task.payload.note_id === noteId) ?? null;
}
