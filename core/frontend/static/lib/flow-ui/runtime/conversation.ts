/**
 * Проекция A2A Tasks в ленту диалога. Один Task — один ход: сообщение пользователя
 * (ROLE_USER из history), активность инструментов, карточки агента (артефакт ``ui`` →
 * slot ``conversation``), reasoning, текст ``response``, реплики HITL
 * (``user_message`` / ``operator_reply`` в порядке артефактов), статус Task.
 */

import { isPlainRecord } from '../../events/payload.js';
import type { FlowUIConversationSettings } from '../../events/wire/flows.gen.js';
import { isSettledTaskState } from '../../a2a/a2a-stream.js';
import {
    CONVERSATION_SLOT_ID,
    OPERATOR_REPLY_ARTIFACT_NAME,
    REASONING_ARTIFACT_NAME,
    RESPONSE_ARTIFACT_NAME,
    UI_ARTIFACT_ID,
    USER_MESSAGE_ARTIFACT_NAME,
} from '../../a2a/constants.js';
import { decodeCompaction, decodePart, filesFromParts, firstDataFromParts, textFromParts } from '../../a2a/parts.js';
import { platformFileIdFromDownloadUrl } from '../../utils/platform-files-url.js';
import { flowUISkillTitle, flowUIText, flowUIToolTitle } from '../utils/text.js';
import { memoryActivity, type MemoryActivityEvent } from './memory-activity.js';
import { taskInterrupt, type FlowUiTaskInterrupt } from './operator-handoff-from-task.js';

type AnyRecord = Record<string, unknown>;
export type FlowUiTask = AnyRecord;

export interface FlowUiStoreLike {
    orderedTasks(): FlowUiTask[];
    state: { files?: unknown };
}

export interface FlowUiActivityItem {
    id: unknown;
    kind: string;
    status: string;
    label: string;
    detail: string;
    percent?: number;
    memory?: MemoryActivityEvent;
    skillId?: string | undefined;
}

export interface ConversationLogEntry {
    id: string;
    role: 'user' | 'assistant';
    author?: AnyRecord | null;
    question?: boolean;
    activity?: FlowUiActivityItem[];
    files?: AnyRecord[];
    text: string;
}

export interface ConversationDraft {
    text: string;
    files: File[];
    missingFiles: number;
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

function artifactsOf(task: FlowUiTask): AnyRecord[] {
    return Array.isArray(task.artifacts) ? task.artifacts.filter(isPlainRecord) : [];
}

function authorOf({ metadata }: AnyRecord): AnyRecord | null {
    return isPlainRecord(metadata) && isPlainRecord(metadata.author) ? metadata.author : null;
}

/** Без ответа сохраняем предыдущего автора. У ответа без подписи автор — основной агент. */
export function lastReplyAuthor(task: FlowUiTask, previous: AnyRecord | null = null): AnyRecord | null {
    const artifacts: unknown[] = Array.isArray(task.artifacts) ? task.artifacts : [];
    for (let index = artifacts.length - 1; index >= 0; index--) {
        const item = artifacts[index];
        if (isPlainRecord(item) && item.name === RESPONSE_ARTIFACT_NAME) return authorOf(item);
    }
    const status = taskStatus(task);
    const message = status?.state === 'TASK_STATE_COMPLETED' && statusMessage(status);
    if (message && textFromParts(message.parts)) return authorOf(message);
    if (Array.isArray(task.history) && task.history.some(item => isPlainRecord(item) && item.role === 'ROLE_AGENT')) {
        for (const entry of conversationLog(task)) if (entry.author !== undefined) previous = entry.author;
    }
    return previous;
}

function taskStatus(task: FlowUiTask): AnyRecord | undefined {
    return isPlainRecord(task.status) ? task.status : undefined;
}

function statusMessage(status: AnyRecord | undefined): AnyRecord | undefined {
    return isPlainRecord(status?.message) ? status.message : undefined;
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

function* taskMessages(task: FlowUiTask) {
    for (const message of Array.isArray(task.history) ? task.history : []) {
        if (!isPlainRecord(message)) continue;
        if (typeof message.taskId === 'string' && message.taskId !== '' && message.taskId !== task.id) continue;
        yield message;
    }
}

export function userMessageOfTask(task: FlowUiTask): ConversationTurnUser | null {
    for (const message of taskMessages(task)) {
        if (message.role !== 'ROLE_USER') continue;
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
    // Takeover messages are acknowledged in history and rendered in dialogue order.
    const dialogueIds = new Set<string>();
    for (const artifact of artifactsOf(task)) {
        if (artifact.name !== USER_MESSAGE_ARTIFACT_NAME || !isPlainRecord(artifact.metadata)) continue;
        const id = artifact.metadata.source_message_id;
        if (typeof id === 'string' && id !== '') dialogueIds.add(id);
    }
    const askUserCallIds = new Set<string>();
    const entries: ConversationLogEntry[] = [];
    for (const raw of taskMessages(task)) {
        const text = textFromParts(raw.parts);
        const metadata = isPlainRecord(raw.metadata) ? raw.metadata : {};
        const toolCalls = Array.isArray(metadata.tool_calls) ? metadata.tool_calls : [];
        const toolCallId = typeof metadata.tool_call_id === 'string' ? metadata.tool_call_id : '';
        const messageId = typeof raw.messageId === 'string' && raw.messageId !== ''
            ? raw.messageId
            : `log-${entries.length}`;
        if (raw.role === 'ROLE_USER') {
            if (dialogueIds.has(messageId)) continue;
            const files = filesFromParts(raw.parts).map(fileRefFromPart);
            if (text !== '' || files.length) entries.push({ id: messageId, role: 'user', text, files });
            askUserCallIds.clear();
            continue;
        }
        if (raw.role !== 'ROLE_AGENT') continue;
        for (const call of toolCalls) {
            if (!isPlainRecord(call) || call.name !== 'ask_user') continue;
            const callId = typeof call.id === 'string' ? call.id : '';
            if (callId !== '') askUserCallIds.add(callId);
            const args = isPlainRecord(call.arguments) ? call.arguments : {};
            const question = typeof args.question === 'string' ? args.question : '';
            if (question !== '') entries.push({ id: callId !== '' ? callId : messageId, role: 'assistant', text: question, question: true, author: authorOf(raw) });
        }
        if (toolCallId !== '' && askUserCallIds.has(toolCallId)) {
            if (text !== '') entries.push({ id: messageId, role: 'user', text });
            askUserCallIds.delete(toolCallId);
            continue;
        }
        if (toolCallId === '' && toolCalls.length === 0 && text !== '') {
            entries.push({ id: messageId, role: 'assistant', text, author: authorOf(raw) });
        }
    }
    return entries;
}

function localToolTarget(args: AnyRecord): string {
    const value = [args.path, args.command, args.pattern, args.from, args.source]
        .find((arg): arg is string => typeof arg === 'string' && arg.length > 0) ?? '';
    return value.length > 48 ? `${value.slice(0, 45)}…` : value;
}

/** Чипы инструментов и ошибок нод из платформенных data-артефактов задачи. */
export function taskActivity(task: FlowUiTask, settings: FlowUIConversationSettings, locale: string, settled = isSettledTaskState(taskStatus(task)?.state)): FlowUiActivityItem[] {
    const showTools = settings.show_activity !== false && settings.tool_calls !== 'hidden';
    const detailed = settings.tool_calls === 'detailed';
    const byId = new Map<string, FlowUiActivityItem>();
    const errors: FlowUiActivityItem[] = [];
    for (const artifact of artifactsOf(task)) {
        const name = typeof artifact.name === 'string' ? artifact.name : '';
        const payload = firstDataFromParts(artifact.parts);
        if (!isPlainRecord(payload)) continue;
        if (name === 'context_compaction') {
            if (settings.show_activity === false) continue;
            const { running, summarized, retained, omitted, changed, ...progress } = decodeCompaction(payload);
            const tools = showTools ? changed : 0;
            if (running ? settled : !(summarized || omitted || tools)) continue;
            const detail = running ? '' : [
                summarized && flowUIText(locale, 'context_summarized', { count: String(summarized) }),
                flowUIText(locale, 'context_kept', { count: String(retained) }),
                tools && flowUIText(locale, 'context_tools', { count: String(tools) }),
                omitted && flowUIText(locale, 'context_omitted', { count: String(omitted) }),
                flowUIText(locale, 'context_original'),
            ].filter(Boolean).join('\n');
            // Multiple LLM calls can share one task. Show only the latest working window.
            byId.set('context_compaction', {
                id: 'context_compaction', kind: 'context', detail,
                label: flowUIText(locale, running ? 'context_working' : summarized ? 'context_summary_ready' : 'context_ready'),
                ...progress,
                status: running ? 'running' : 'done',
            });
            continue;
        }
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
        const memory = memoryActivity(artifact.artifactId, name, payload);
        if (memory) {
            if (settings.show_activity === false || settings.show_memory === false) continue;
            const channels = memory.channels.map(c => flowUIText(locale, `memory_channel_${c}`)).join(' · ');
            const names = memory.entities.slice(0, 3).map(entity => entity.name).join(' · ');
            const label = memory.kind === 'retain' ? flowUIText(locale, 'memory_retain_written')
                : memory.hitCount > 0 ? flowUIText(locale, 'memory_recall_hits', { count: String(memory.hitCount) })
                    : flowUIText(locale, 'memory_recall_empty');
            // Resuming a client tool can repeat the same recall. Preserve every write and distinct result.
            const key = memory.kind === 'retain' ? memory.id
                : 'recall:' + JSON.stringify([memory.namespace, memory.namespaces, memory.hitCount, memory.channels, memory.entities]);
            byId.set(key, {
                id: memory.id, kind: memory.kind === 'recall' ? 'memory' : 'memory_retain',
                label, detail: [names, channels].filter(Boolean).join('\n'), status: 'done', memory,
            });
            continue;
        }
        if (typeof payload.tool !== 'string' || typeof payload.tool_call_id !== 'string') continue;
        if (payload.tool === 'ask_user') continue;
        if ((payload.tool === 'hitl_operator_task' || payload.tool === 'handoff_to_flow') && !('result' in payload)
            && (taskInterrupt(task)?.continues || taskDialogue(task).length)) continue;
        const isSkill = payload.tool === 'load_agent_skill';
        if (isSkill ? settings.show_skill_loads === false : !showTools) continue;
        const previous = byId.get(payload.tool_call_id);
        const isResult = Object.prototype.hasOwnProperty.call(payload, 'result');
        let detail = previous ? previous.detail : '';
        if (detailed && !isResult && payload.args && typeof payload.args === 'object') detail = JSON.stringify(payload.args);
        if (detailed && isResult && typeof payload.result === 'string') detail = payload.result.slice(0, 160);
        const args = isPlainRecord(payload.args) ? payload.args : {};
        const skill = isSkill && typeof args.agent_skill_id === 'string' && args.agent_skill_id;
        const isLocal = payload.tool.startsWith('local_');
        const target = isLocal && localToolTarget(args);
        const title = skill ? flowUISkillTitle(locale, skill) : flowUIToolTitle(locale, payload.tool);
        const label = target ? `${title} · ${target}` : skill ? title : previous?.label ?? title;
        const outcome = payload.outcome;
        const status = outcome === 'error' || outcome === 'rejected' || outcome === 'cancelled'
            ? outcome : outcome === 'ok' ? 'done' : 'unconfirmed';
        byId.set(payload.tool_call_id, {
            id: payload.tool_call_id,
            kind: isSkill ? 'skill' : isLocal ? 'local_tool' : 'tool',
            ...(isSkill ? { skillId: skill || previous?.skillId } : {}),
            label, detail, status: isResult ? status : previous?.status ?? 'running',
        });
    }
    if (settled) {
        const interrupted = taskStatus(task)?.state === 'TASK_STATE_INPUT_REQUIRED';
        for (const item of byId.values()) if (item.status === 'running') item.status = interrupted ? 'waiting' : 'unconfirmed';
    }
    return [...byId.values(), ...errors];
}

/** Карточки агента в ленте: рендеры одного ``block_id`` заменяют друг друга на месте первого. */
export function taskCards(task: FlowUiTask): AnyRecord[] {
    const artifact = isPlainRecord(task.artifactsById) ? task.artifactsById[UI_ARTIFACT_ID] : null;
    if (!isPlainRecord(artifact)) return [];
    const parts = artifact.parts;
    const cards = new Map<unknown, AnyRecord>();
    for (const part of Array.isArray(parts) ? parts : []) {
        const decoded = decodePart(part);
        if (decoded.kind !== 'ui') continue;
        const event = decoded.event;
        if (event.kind !== 'render' || event.slot_id !== CONVERSATION_SLOT_ID) continue;
        for (const block of Array.isArray(event.blocks) ? event.blocks : []) {
            if (isPlainRecord(block)) cards.set(block.block_id, block);
        }
    }
    return [...cards.values()];
}

export function taskText(task: FlowUiTask, artifactName: string, separator = ''): string {
    return artifactsOf(task)
        .filter((artifact) => artifact.name === artifactName)
        .map((artifact) => textFromParts(artifact.parts)).filter(Boolean)
        .join(separator);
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

export function taskErrorText(task: FlowUiTask, settings: FlowUIConversationSettings, locale: string): string {
    const status = taskStatus(task);
    if (status?.state !== 'TASK_STATE_FAILED') return '';
    const message = statusMessage(status);
    if (isPlainRecord(message?.metadata)) {
        if (message.metadata.llm_limit === 'input') return flowUIText(locale, 'turn_input_limit');
        if (message.metadata.llm_limit === 'output') return flowUIText(locale, 'turn_output_limit');
    }
    if (settings.errors === 'detailed') {
        const detail = textFromParts(message?.parts);
        if (detail !== '') return detail;
    }
    if (isPlainRecord(message?.metadata) && message.metadata.access_denied === true) {
        return flowUIText(locale, 'turn_toast_error_access');
    }
    return flowUIText(locale, 'turn_toast_error_generic');
}

/**
 * Вопрос interrupt, дословно повторяющий текст ответа (LLM уже озвучил его в ``response``),
 * не показывается вторым пузырём: остаются только kind и действия (OAuth, ожидание оператора).
 */
function interruptWithoutEcho(interrupt: FlowUiTaskInterrupt | null, text: string): FlowUiTaskInterrupt | null {
    return interrupt && interrupt.kind !== 'user_message' && interrupt.question && interrupt.question.trim() === text.trim()
        ? { ...interrupt, question: '' } : interrupt;
}

// Each ask_user call ends a response stream. Its id joins the ordered artifacts to the
// history snapshot, including after reopening a task with several interruptions.
function exchangeLog(task: FlowUiTask, settings: FlowUIConversationSettings, locale: string) {
    const entries: ConversationLogEntry[] = [];
    const artifacts = artifactsOf(task);
    const boundaries = new Map<string, number>();
    for (const [index, artifact] of artifacts.entries()) {
        if (typeof artifact.name === 'string' && artifact.name.startsWith('tool_call:')) {
            boundaries.set(artifact.name.slice('tool_call:'.length), index);
        }
    }
    let start = 0;
    for (const entry of conversationLog(task)) {
        if (entry.question) {
            const end = boundaries.get(entry.id);
            if (end !== undefined && end >= start) {
                const previous = { artifacts: artifacts.slice(start, end) };
                const text = taskText(previous, RESPONSE_ARTIFACT_NAME, '\n\n');
                const activity = taskActivity(previous, settings, locale, true);
                const reasoning = settings.show_reasoning && reasoningActivity(taskText(previous, REASONING_ARTIFACT_NAME), locale);
                if (reasoning) activity.push(reasoning);
                const prior = entries.at(-1);
                if (text && text.trim() !== entry.text.trim() && !(prior?.role === 'assistant' && prior.text === text)) {
                    entries.push({ id: `response:${entry.id}`, role: 'assistant', text, activity, author: lastReplyAuthor(previous) });
                } else entry.activity = activity;
                start = end + 1;
            }
        }
        entries.push(entry);
    }
    return { entries, current: { ...task, artifacts: artifacts.slice(start) } };
}

export function reasoningActivity(detail: string, locale: string) {
    return detail ? { id: 'reasoning', kind: 'reasoning', status: 'done', label: flowUIText(locale, 'reasoning'), detail } : null;
}

export function conversationTurn(task: FlowUiTask, settings: FlowUIConversationSettings, locale: string, resumingTaskId?: string | null): ConversationTurn {
    const status = taskStatus(task);
    const state = typeof status?.state === 'string' ? status.state : 'TASK_STATE_SUBMITTED';
    const resuming = typeof task.id === 'string' && task.id === resumingTaskId;
    const settled = !resuming && isSettledTaskState(state);
    const error = taskErrorText(task, settings, locale);
    const { entries, current } = exchangeLog(task, settings, locale);
    const interrupt = resuming ? null : taskInterrupt(task);
    let text = taskText(current, RESPONSE_ARTIFACT_NAME, '\n\n');
    if (text === '' && interrupt !== null && interrupt.kind === 'user_message') text = interrupt.question;
    if (text === '' && state === 'TASK_STATE_COMPLETED') text = textFromParts(statusMessage(status)?.parts);
    const last = entries.at(-1);
    // A saved final model message can mirror just the last stream after earlier tool calls.
    if (last?.role === 'assistant' && !last.question
        && (last.text.trim() === text.trim() || text.trim().endsWith(`\n\n${last.text.trim()}`))) entries.pop();
    if (last?.question && last.text.trim() === text.trim()) text = '';
    const dialogue = taskDialogue(task);
    const closing = dialogue.at(-1);
    // A completed handoff can carry the operator's closing reply both as a
    // task result and as a dialogue event. Only the latter retains authorship.
    if (state === 'TASK_STATE_COMPLETED' && closing?.role === 'operator' && closing.text.trim() === text.trim()) text = '';
    const activity = taskActivity(current, settings, locale, settled).filter(item => item.kind !== 'error' || item.label !== error);
    const skills = new Set([...activity, ...entries.flatMap(entry => entry.activity ?? [])].map(item => item.skillId));
    return {
        taskId: typeof task.id === 'string' ? task.id : '',
        state, settled,
        user: userMessageOfTask(task),
        entries,
        activity,
        cards: taskCards(task).filter(card => {
            if (card.type === 'reflection') return settings.show_reflection !== false;
            if (card.type !== 'skill_activity') return true;
            return settings.show_skill_loads !== false && !skills.has(String(card.agent_skill_id));
        }),
        reasoning: settings.show_reasoning === true ? taskText(current, REASONING_ARTIFACT_NAME) : '',
        text,
        author: text ? lastReplyAuthor(current) : null,
        dialogue,
        interrupt: interruptWithoutEcho(interrupt, text),
        error,
    };
}

export function sessionFileKey(file: AnyRecord): string {
    if (typeof file.file_id === 'string' && file.file_id) return file.file_id;
    return typeof file.url === 'string' ? file.url : '';
}

/** Уникальные FileRef сессии: вложения пользователя и файлы из проекции ``state.files``. */
export function sessionFiles(store: FlowUiStoreLike): AnyRecord[] {
    const byKey = new Map<string, AnyRecord>();
    const put = (ref: unknown) => {
        if (!isPlainRecord(ref)) return;
        const record = ref;
        const key = sessionFileKey(record);
        if (!key) return;
        const previous = byKey.get(key);
        byKey.set(key, { ...(previous === undefined ? {} : previous), ...record });
    };
    for (const task of store.orderedTasks()) {
        for (const message of taskMessages(task)) {
            if (message.role === 'ROLE_USER') filesFromParts(message.parts).forEach(file => put(fileRefFromPart(file)));
        }
    }
    if (Array.isArray(store.state.files)) store.state.files.forEach(put);
    return [...byKey.values()];
}
