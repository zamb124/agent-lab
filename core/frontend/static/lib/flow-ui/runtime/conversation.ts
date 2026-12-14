/**
 * Проекция A2A Tasks в ленту диалога. Один Task — один ход: сообщение пользователя
 * (ROLE_USER из history), активность инструментов, карточки агента (артефакт ``ui`` →
 * slot ``conversation``), reasoning, текст ``response``, реплики HITL
 * (``user_message`` / ``operator_reply`` в порядке артефактов), статус Task.
 */

import { isPlainRecord } from '../../events/payload.js';
import { isSettledTaskState } from '../../a2a/a2a-stream.js';
import {
    CONVERSATION_SLOT_ID,
    OPERATOR_REPLY_ARTIFACT_NAME,
    REASONING_ARTIFACT_NAME,
    RESPONSE_ARTIFACT_NAME,
    UI_ARTIFACT_ID,
    USER_MESSAGE_ARTIFACT_NAME,
} from '../../a2a/constants.js';
import { decodePart, filesFromParts, firstDataFromParts, textFromParts } from '../../a2a/parts.js';
import { platformFileIdFromDownloadUrl } from '../../utils/platform-files-url.js';
import { flowUIText } from '../utils/text.js';
import { taskInterrupt, type FlowUiTaskInterrupt } from './operator-handoff-from-task.js';

export interface FlowUiTask extends Record<string, unknown> {
    id?: unknown;
    status?: unknown;
    history?: unknown;
    artifacts?: unknown;
    artifactsById?: unknown;
    metadata?: unknown;
}

export interface FlowUiSettings extends Record<string, unknown> {
    show_activity?: boolean;
    tool_calls?: string | undefined;
    errors?: string | undefined;
    show_skill_loads?: boolean;
    show_reasoning?: boolean;
}

export interface FlowUiStoreLike {
    orderedTasks(): FlowUiTask[];
    state: { files?: unknown };
    task(id: string | null): FlowUiTask | null | undefined;
    activeTaskId: string | null;
}

export interface FlowUiMemoryDetail {
    kind: 'recall' | 'retain';
    namespace: string;
    hitCount: number;
    writtenCount: number;
    durationMs: number;
    channels: string[];
    entities: Array<{ name: string; entityType: string; sourceUrl?: string; score: number }>;
}

export interface FlowUiActivityItem {
    id: unknown;
    kind: string;
    status: string;
    label: string;
    detail: string;
    memory?: FlowUiMemoryDetail;
}

export interface ConversationLogEntry {
    id: string;
    role: 'user' | 'assistant';
    text: string;
}

export interface ConversationTurnUser {
    text: string;
    files: Record<string, unknown>[];
    action: Record<string, unknown> | null;
}

export interface ConversationTurnDialogueItem {
    id: unknown;
    role: 'user' | 'operator';
    text: string;
    author: Record<string, unknown> | null;
}

export interface ConversationTurn {
    taskId: string;
    state: string;
    settled: boolean;
    user: ConversationTurnUser | null;
    entries: ConversationLogEntry[];
    activity: FlowUiActivityItem[];
    cards: Record<string, unknown>[];
    reasoning: string;
    text: string;
    author: Record<string, unknown> | null;
    dialogue: ConversationTurnDialogueItem[];
    interrupt: FlowUiTaskInterrupt | null;
    error: string;
}

type AnyRecord = Record<string, unknown>;

function artifactsOf(task: FlowUiTask): AnyRecord[] {
    return Array.isArray(task.artifacts) ? task.artifacts.filter(isPlainRecord) : [];
}

function authorOf(artifact: AnyRecord): AnyRecord | null {
    const metadata = artifact.metadata;
    if (!isPlainRecord(metadata) || !isPlainRecord(metadata.author)) {
        return null;
    }
    return metadata.author;
}

function taskStatus(task: FlowUiTask): AnyRecord | undefined {
    return isPlainRecord(task.status) ? task.status : undefined;
}

function statusMessage(status: AnyRecord | undefined): AnyRecord | undefined {
    if (status === undefined || !isPlainRecord(status.message)) {
        return undefined;
    }
    return status.message;
}

/** FileRef из A2A file Part (клиентское вложение пользователя). */
function fileRefFromPart(file: { url: string; filename: string; mediaType: string }): AnyRecord {
    // A2A file Part несёт только url; у платформенного вложения это download-ссылка
    // с file_id в пути — восстанавливаем, чтобы панель файлов открывала viewer,
    // а дедуп в sessionFiles сходился с серверным state.files по ключу file_id.
    const fileId = platformFileIdFromDownloadUrl(file.url);
    return {
        file_id: fileId !== '' ? fileId : null,
        url: file.url,
        original_name: file.filename !== '' ? file.filename : file.url.split('/').pop(),
        content_type: file.mediaType !== '' ? file.mediaType : 'application/octet-stream',
        file_size: null,
    };
}

export function userMessageOfTask(task: FlowUiTask): ConversationTurnUser | null {
    const history = Array.isArray(task.history) ? task.history : [];
    for (const raw of history) {
        if (!isPlainRecord(raw)) continue;
        const message = raw;
        if (message.role !== 'ROLE_USER') continue;
        if (typeof message.taskId === 'string' && message.taskId !== '' && message.taskId !== task.id) continue;
        const decoded = (Array.isArray(message.parts) ? message.parts : []).map(decodePart);
        const action = decoded.find((part) => part.kind === 'ui_action');
        return {
            text: textFromParts(message.parts),
            files: filesFromParts(message.parts).map(fileRefFromPart),
            action: action && action.kind === 'ui_action' ? action.action : null,
        };
    }
    return null;
}

/** Реплики хода из history Task: текст пользователя, вопрос ask_user и ответ, которым закрыт tool call. */
export function conversationLog(task: FlowUiTask): ConversationLogEntry[] {
    const history = Array.isArray(task.history) ? task.history : [];
    const askUserCallIds = new Set<string>();
    const entries: ConversationLogEntry[] = [];
    for (const raw of history) {
        if (!isPlainRecord(raw)) continue;
        if (typeof raw.taskId === 'string' && raw.taskId !== '' && raw.taskId !== task.id) continue;
        const text = textFromParts(raw.parts);
        const metadata = isPlainRecord(raw.metadata) ? raw.metadata : {};
        const toolCalls = Array.isArray(metadata.tool_calls) ? metadata.tool_calls : [];
        const toolCallId = typeof metadata.tool_call_id === 'string' ? metadata.tool_call_id : '';
        const messageId = typeof raw.messageId === 'string' && raw.messageId !== ''
            ? raw.messageId
            : `log-${entries.length}`;
        if (raw.role === 'ROLE_USER') {
            if (text !== '') entries.push({ id: messageId, role: 'user', text });
            continue;
        }
        if (raw.role !== 'ROLE_AGENT') continue;
        for (const call of toolCalls) {
            if (!isPlainRecord(call) || call.name !== 'ask_user') continue;
            const callId = typeof call.id === 'string' ? call.id : '';
            if (callId !== '') askUserCallIds.add(callId);
            const args = isPlainRecord(call.arguments) ? call.arguments : {};
            const question = typeof args.question === 'string' ? args.question : '';
            if (question !== '') entries.push({ id: callId !== '' ? callId : messageId, role: 'assistant', text: question });
        }
        if (toolCallId !== '' && askUserCallIds.has(toolCallId)) {
            if (text !== '') entries.push({ id: messageId, role: 'user', text });
            continue;
        }
        if (toolCallId === '' && toolCalls.length === 0 && text !== '') {
            entries.push({ id: messageId, role: 'assistant', text });
        }
    }
    return entries;
}


/** Ключевой аргумент local-инструмента для подписи чипа: путь, команда или паттерн. */
function localToolTarget(args: unknown): string {
    if (!isPlainRecord(args)) return '';
    for (const key of ['path', 'command', 'pattern', 'source'] as const) {
        const value = args[key];
        if (typeof value === 'string' && value !== '') {
            return value.length > 48 ? `${value.slice(0, 45)}…` : value;
        }
    }
    return '';
}

/** Чипы инструментов и ошибок нод из платформенных data-артефактов задачи. */
export function taskActivity(task: FlowUiTask, settings: FlowUiSettings, locale: string): FlowUiActivityItem[] {
    const showTools = settings.show_activity !== false && settings.tool_calls !== 'hidden';
    const detailed = settings.tool_calls === 'detailed';
    const byId = new Map<string, FlowUiActivityItem>();
    const errors: FlowUiActivityItem[] = [];
    for (const artifact of artifactsOf(task)) {
        const name = typeof artifact.name === 'string' ? artifact.name : '';
        const payload = firstDataFromParts(artifact.parts);
        if (!isPlainRecord(payload)) continue;
        if (name.startsWith('node_error_')) {
            const detail = typeof payload.error === 'string' ? payload.error : '';
            errors.push({
                id: artifact.artifactId,
                kind: 'error',
                status: 'error',
                label: settings.errors === 'detailed' && detail !== '' ? detail : flowUIText(locale, 'turn_toast_error_generic'),
                detail: settings.errors === 'detailed' ? detail : '',
            });
            continue;
        }
        // Активность памяти: recall/retain артефакты едут тем же artifact-контуром —
        // каждый чат видит, как агент обращается к памяти, живьём и по-человечески
        if (name.startsWith('memory:recall:')) {
            if (settings.show_activity === false) continue;
            const hits = typeof payload.hit_count === 'number' ? payload.hit_count : 0;
            const topItems = Array.isArray(payload.top) ? payload.top : [];
            const names = topItems
                .map((t) => (isPlainRecord(t) && typeof t.name === 'string' ? t.name : ''))
                .filter((n) => n !== '')
                .slice(0, 3);
            const channels = isPlainRecord(payload.channels) ? Object.keys(payload.channels) : [];
            const channelLabels = channels
                .map((c) => flowUIText(locale, `memory_channel_${c}`))
                .filter((c) => c !== '')
                .join(' · ');
            const label = hits > 0
                ? flowUIText(locale, 'memory_recall_hits').replace('{count}', String(hits))
                : flowUIText(locale, 'memory_recall_empty');
            const entities = topItems
                .filter((t) => isPlainRecord(t) && typeof t.name === 'string' && t.name !== '')
                .map((t) => ({
                    name: String(t.name),
                    ...(typeof t.source_url === 'string' && /^https?:\/\//i.test(t.source_url)
                        ? { sourceUrl: t.source_url } : {}),
                    entityType: typeof t.entity_type === 'string' ? t.entity_type : '',
                    score: typeof t.score === 'number' ? t.score : 0,
                }));
            byId.set(String(artifact.artifactId), {
                id: artifact.artifactId,
                kind: 'memory',
                label,
                detail: [names.join(' · '), channelLabels].filter((s) => s !== '').join('\n'),
                status: 'done',
                memory: {
                    kind: 'recall',
                    namespace: typeof payload.namespace === 'string' ? payload.namespace : '',
                    hitCount: hits,
                    writtenCount: 0,
                    durationMs: typeof payload.duration_ms === 'number' ? payload.duration_ms : 0,
                    channels,
                    entities,
                },
            });
            continue;
        }
        if (name.startsWith('memory:retain:')) {
            if (settings.show_activity === false) continue;
            const written = typeof payload.written_count === 'number' ? payload.written_count : 0;
            byId.set(String(artifact.artifactId), {
                id: artifact.artifactId,
                kind: 'memory_retain',
                label: flowUIText(locale, 'memory_retain_written'),
                detail: '',
                status: 'done',
                memory: {
                    kind: 'retain',
                    namespace: typeof payload.namespace === 'string' ? payload.namespace : '',
                    hitCount: 0,
                    writtenCount: written,
                    durationMs: 0,
                    channels: [],
                    entities: [],
                },
            });
            continue;
        }
        if (typeof payload.tool !== 'string' || typeof payload.tool_call_id !== 'string') continue;
        const isSkill = payload.tool === 'load_agent_skill';
        if (isSkill ? settings.show_skill_loads === false : !showTools) continue;
        const previous = byId.get(payload.tool_call_id);
        const isResult = Object.prototype.hasOwnProperty.call(payload, 'result');
        let detail = previous ? previous.detail : '';
        if (detailed && !isResult && payload.args && typeof payload.args === 'object') detail = JSON.stringify(payload.args);
        if (detailed && isResult && typeof payload.result === 'string') detail = payload.result.slice(0, 160);
        const args = payload.args;
        const skillId = isPlainRecord(args) && typeof args.agent_skill_id === 'string'
            ? args.agent_skill_id
            : '';
        // Инструменты local_* исполняются на компьютере пользователя (десктопный компаньон):
        // выделяем их отдельным kind и человеческой подписью с ключевым аргументом —
        // пользователь с первого взгляда видит, ЧТО происходит на ЕГО машине.
        const isLocal = !isSkill && payload.tool.startsWith('local_');
        let label = isSkill && skillId !== '' ? skillId : (previous ? previous.label : payload.tool);
        if (isLocal) {
            const target = localToolTarget(args);
            const verb = payload.tool.slice('local_'.length);
            // result-артефакт не несёт args — сохраняем подпись с путём, собранную на call-артефакте
            label = target !== '' ? `${verb} · ${target}` : (previous ? previous.label : verb);
        }
        byId.set(payload.tool_call_id, {
            id: payload.tool_call_id,
            kind: isSkill ? 'skill' : isLocal ? 'local_tool' : 'tool',
            label,
            detail,
            status: isResult || (previous && previous.status === 'done') ? 'done' : 'running',
        });
    }
    if (isSettledTaskState(taskStatus(task)?.state)) {
        for (const item of byId.values()) if (item.status === 'running') item.status = 'done';
    }
    return [...byId.values(), ...errors];
}

/** Карточки агента в ленте: рендеры одного ``block_id`` заменяют друг друга на месте первого. */
export function taskCards(task: FlowUiTask): AnyRecord[] {
    const byId = isPlainRecord(task.artifactsById) ? task.artifactsById : null;
    const artifact = byId ? byId[UI_ARTIFACT_ID] : null;
    if (!isPlainRecord(artifact)) return [];
    const parts = artifact.parts;
    const cards = new Map<unknown, AnyRecord>();
    for (const part of Array.isArray(parts) ? parts : []) {
        const decoded = decodePart(part);
        if (decoded.kind !== 'ui') continue;
        const event = decoded.event;
        if (event.kind !== 'render' || event.slot_id !== CONVERSATION_SLOT_ID) continue;
        const blocks = Array.isArray(event.blocks) ? event.blocks : [];
        for (const block of blocks) {
            if (!isPlainRecord(block)) continue;
            cards.set(block.block_id, block);
        }
    }
    return [...cards.values()];
}

export function taskText(task: FlowUiTask, artifactName: string): string {
    return artifactsOf(task)
        .filter((artifact) => artifact.name === artifactName)
        .map((artifact) => textFromParts(artifact.parts))
        .join('');
}

/** Реплики HITL в порядке артефактов: пользователь ↔ оператор во время takeover. */
export function taskDialogue(task: FlowUiTask): ConversationTurnDialogueItem[] {
    const items: ConversationTurnDialogueItem[] = [];
    for (const artifact of artifactsOf(task)) {
        if (artifact.name === USER_MESSAGE_ARTIFACT_NAME) {
            items.push({ id: artifact.artifactId, role: 'user', text: textFromParts(artifact.parts), author: null });
        } else if (artifact.name === OPERATOR_REPLY_ARTIFACT_NAME) {
            items.push({ id: artifact.artifactId, role: 'operator', text: textFromParts(artifact.parts), author: authorOf(artifact) });
        }
    }
    return items;
}

export function taskErrorText(task: FlowUiTask, settings: FlowUiSettings, locale: string): string {
    const status = taskStatus(task);
    if (status?.state !== 'TASK_STATE_FAILED') return '';
    if (settings.errors === 'detailed') {
        const message = statusMessage(status);
        const detail = textFromParts(message?.parts);
        if (detail !== '') return detail;
    }
    return flowUIText(locale, 'turn_toast_error_generic');
}

/**
 * Вопрос interrupt, дословно повторяющий текст ответа (LLM уже озвучил его в ``response``),
 * не показывается вторым пузырём: остаются только kind и действия (OAuth, ожидание оператора).
 */
function interruptWithoutEcho(interrupt: FlowUiTaskInterrupt | null, text: string): FlowUiTaskInterrupt | null {
    if (interrupt === null || interrupt.kind === 'user_message' || interrupt.question === '') return interrupt;
    if (interrupt.question.trim() !== text.trim()) return interrupt;
    return { ...interrupt, question: '' };
}

/**
 * @returns {{
 *   taskId: string, state: string, settled: boolean,
 *   user: { text: string, files: object[], action: object | null } | null,
 *   activity: object[], cards: object[], reasoning: string, text: string,
 *   author: object | null, dialogue: object[], interrupt: object | null,
 *   error: string, files: object[],
 * }}
 */
export function conversationTurn(task: FlowUiTask, settings: FlowUiSettings, locale: string): ConversationTurn {
    const status = taskStatus(task);
    const state = typeof status?.state === 'string' ? status.state : 'TASK_STATE_SUBMITTED';
    const settled = isSettledTaskState(state);
    const error = taskErrorText(task, settings, locale);
    const responseArtifact = artifactsOf(task).find((artifact) => artifact.name === RESPONSE_ARTIFACT_NAME);
    const interrupt = taskInterrupt(task);
    let text = taskText(task, RESPONSE_ARTIFACT_NAME);
    if (text === '' && interrupt !== null && interrupt.kind === 'user_message') text = interrupt.question;
    if (text === '' && state === 'TASK_STATE_COMPLETED') {
        const message = statusMessage(status);
        text = textFromParts(message?.parts);
    }
    const dialogue = taskDialogue(task);
    const closing = dialogue.at(-1);
    // A completed handoff can carry the operator's closing reply both as a
    // task result and as a dialogue event. Only the latter retains authorship.
    if (state === 'TASK_STATE_COMPLETED' && closing?.role === 'operator' && closing.text.trim() === text.trim()) {
        text = '';
    }
    return {
        taskId: typeof task.id === 'string' ? task.id : '',
        state,
        settled,
        user: userMessageOfTask(task),
        entries: conversationLog(task),
        activity: taskActivity(task, settings, locale).filter(
            item => item.kind !== 'error' || item.label !== error,
        ),
        cards: taskCards(task),
        reasoning: settings.show_reasoning === true ? taskText(task, REASONING_ARTIFACT_NAME) : '',
        text,
        author: responseArtifact ? authorOf(responseArtifact) : null,
        dialogue,
        interrupt: interruptWithoutEcho(interrupt, text),
        error,
    };
}

export function conversationTurns(store: FlowUiStoreLike, settings: FlowUiSettings, locale: string): ConversationTurn[] {
    return store.orderedTasks().map((task) => conversationTurn(task, settings, locale));
}

/** Уникальные FileRef сессии: вложения пользователя и файлы из проекции ``state.files``. */
export function sessionFiles(store: FlowUiStoreLike): AnyRecord[] {
    const byKey = new Map<string, AnyRecord>();
    const put = (ref: unknown) => {
        if (!isPlainRecord(ref)) return;
        const record = ref;
        const key = typeof record.file_id === 'string' && record.file_id !== '' ? record.file_id : record.url;
        if (typeof key !== 'string' || key === '') return;
        const previous = byKey.get(key);
        byKey.set(key, { ...(previous === undefined ? {} : previous), ...record });
    };
    for (const task of store.orderedTasks()) {
        const user = userMessageOfTask(task);
        if (user) user.files.forEach(put);
    }
    if (Array.isArray(store.state.files)) store.state.files.forEach(put);
    return [...byKey.values()];
}
