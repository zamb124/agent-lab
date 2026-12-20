/**
 * Единое состояние клиента Flow UI.
 *
 * - ``interface`` — ответ ``GET .../interface`` (document, viewer, look, capabilities, flow_identity);
 * - ``state`` — проекция ExecutionState: свёртка артефактов ``state`` всех Tasks контекста
 *   (snapshot ``application/json`` + патчи RFC 6902) в порядке их появления;
 * - ``edits`` — локальные значения полей ввода до отправки действия;
 * - ``slots`` — последний рендер агента в именованные ``slot``-блоки (артефакт ``ui``);
 * - ``tasks`` — аккумулятор A2A Tasks (история диалога, статусы, артефакты);
 * - ``pageId`` — активная страница документа.
 */

import { plainDay, utcInstant } from '../../utils/instant.js';
import type { TaskWorkspace } from '../../utils/created-task-catalog.js';
import { isPlainRecord, recordField } from '../../events/payload.js';
import { isInterruptedTaskState, isSettledTaskState, isTerminalTaskState } from '../../a2a/a2a-stream.js';
import type { A2aFileSource, A2aUiActionInput } from '../../a2a/a2a-codec.js';
import { historyHasUserMessage } from '../../a2a/a2a-task-queries.js';
import { applyA2AFrame, createA2ATaskAccumulator } from '../../a2a/a2a-task-accumulator.js';
import { CONVERSATION_SLOT_ID, INPUT_BLOCK_TYPES, STATE_ARTIFACT_ID, UI_ARTIFACT_ID } from '../../a2a/constants.js';
import { applyJsonPatch, decodePart } from '../../a2a/parts.js';
import { resolvedText, valueAtPath } from './templating.js';

export type FlowUiRecord = Record<string, unknown>;

export interface FlowUiBlock extends FlowUiRecord {
    type: string;
    field?: unknown;
    required?: boolean;
    blocks?: unknown;
    columns?: unknown;
    tabs?: unknown;
    settings?: unknown;
}

export interface FlowUiPage extends FlowUiRecord {
    page_id: string;
    show_in_navigation?: boolean;
    blocks: FlowUiBlock[];
}

export interface FlowUiDocument extends FlowUiRecord {
    pages: FlowUiPage[];
    start_page_id: string;
}

export interface FlowUiInterfaceResponse extends FlowUiRecord {
    document: FlowUiDocument;
}

export interface FlowUiUiEvent extends FlowUiRecord {
    kind: string;
    slot_id?: unknown;
    page_id?: unknown;
    blocks?: unknown;
}

export interface CollectFieldsResult {
    fields: Record<string, unknown>;
    missing: Set<string>;
}

/** Хост ``<platform-flow-ui>``, видимый рендерерам блоков через ``ctx.host``. */
export interface FlowUiHostLike {
    voiceSessionActive: boolean;
    voiceSessionReady(): boolean;
    toggleVoiceSession(): void;
    openBrowserPreview(options: Record<string, unknown>): void;
}

/** Контекст рендера блоков (см. ``blocks/registry.js``); расширяет ``TemplateContext``. */
export interface FlowUiRenderContext {
    personalWorkspace?: TaskWorkspace | null;
    editing: boolean;
    state: FlowUiRecord;
    locale: string;
    readonly: boolean;
    pending: boolean;
    platformUiOrigin: string;
    theme?: unknown;
    selectedBlockId?: string | null;
    flowIdentity?: FlowUiRecord | null;
    slots: Record<string, unknown>;
    fieldErrors: Set<string>;
    uploading: Set<string>;
    store: FlowUIStore;
    host: FlowUiHostLike;
    fieldValue(field: unknown): unknown;
    onFieldChange(field: unknown, value: unknown): void;
    onAction(block: FlowUiBlock, action: unknown): void;
    onNavigate(pageId: unknown): void;
    onOpenUrl(url: string): void;
    onPrompt(prompt: string): void;
    onFilesSelected(block: FlowUiBlock, files: unknown): void;
    onHtmlBridgeEvent?: unknown;
    renderBlocks?(blocks: unknown): unknown;
    requestUpdate(): void;
}

export type FlowUiBlockRenderer = (block: FlowUiBlock, ctx: FlowUiRenderContext) => unknown;

export interface ApplyFrameResult {
    accumulator: ReturnType<typeof createA2ATaskAccumulator>;
    changedTaskId: string | null;
    frameKind: string | null;
    message?: FlowUiRecord;
    uiEvents: FlowUiUiEvent[];
}

function isBlock(value: unknown): value is FlowUiBlock {
    return isPlainRecord(value) && typeof value.type === 'string';
}

function isUiEvent(value: Record<string, unknown>): value is FlowUiUiEvent {
    return typeof value.kind === 'string';
}

/** ``html`` с ``field`` пишет поле через ``flowUi.setValue`` наравне с блоками ввода. */
function writesField(block: FlowUiBlock): boolean {
    return INPUT_BLOCK_TYPES.has(block.type) || (block.type === 'html' && block.field !== null && block.field !== undefined);
}

function isEmptyFieldValue(value: unknown): boolean {
    return value === undefined || value === null || value === '' || (Array.isArray(value) && value.length === 0);
}

interface PendingMessage {
    messageId: string;
    text: string;
    files: A2aFileSource[];
    action?: A2aUiActionInput | null;
}

export class FlowUIStore {
    interface: FlowUiInterfaceResponse | null = null;
    document: FlowUiDocument | null = null;
    pageId: string | null = null;
    state: FlowUiRecord = {};
    edits: Record<string, unknown> = {};
    fieldErrors = new Set<string>();
    uploading = new Set<string>();
    blockLocal = new Map<string, FlowUiRecord>();
    slots: Record<string, unknown> = {};
    tasks = createA2ATaskAccumulator();
    contextId: string | null = null;
    activeTaskId: string | null = null;
    revealTaskId: string | null = null;
    pending: PendingMessage | null = null;
    deliveryUnconfirmed = false;
    checkingDelivery = false;
    streaming = false;
    resumingTaskId: string | null = null;
    offline = false;
    executingDevice: string | null = null;
    cancelling = false;
    private _cancelFailedFor: string | null = null;
    error: unknown = null;
    private readonly _taskStates = new Map<string, FlowUiRecord>();
    private readonly _listeners = new Set<(store: FlowUIStore) => void>();

    subscribe(listener: (store: FlowUIStore) => void): () => boolean {
        if (typeof listener !== 'function') throw new Error('flow-ui: store listener must be a function');
        this._listeners.add(listener);
        return () => this._listeners.delete(listener);
    }

    emitChange(): void {
        for (const listener of [...this._listeners]) listener(this);
    }

    setInterface(interfaceResponse: FlowUiInterfaceResponse): void {
        if (!isPlainRecord(interfaceResponse) || !isPlainRecord(interfaceResponse.document)) {
            throw new Error('flow-ui: interface response requires document');
        }
        this.interface = interfaceResponse;
        this.setDocument(interfaceResponse.document);
    }

    /** Локальный документ (редактор/предпросмотр) поверх серверного ответа. */
    setDocument(document: FlowUiDocument): void {
        if (!isPlainRecord(document) || !Array.isArray(document.pages) || document.pages.length === 0) {
            throw new Error('flow-ui: document requires pages');
        }
        this.document = document;
        if (this.pageId === null || !this.page(this.pageId)) {
            if (!this.page(document.start_page_id)) {
                throw new Error(`flow-ui: document start_page_id ${JSON.stringify(document.start_page_id)} is not a page`);
            }
            this.pageId = document.start_page_id;
        }
        this.emitChange();
    }

    get navigationPages(): FlowUiPage[] {
        return this.document?.pages.filter(page => page.show_in_navigation !== false) ?? [];
    }

    page(pageId: string | null): FlowUiPage | null {
        if (!this.document) return null;
        const page = this.document.pages.find((item) => item.page_id === pageId);
        return page === undefined ? null : page;
    }

    navigate(pageId: string): void {
        if (!this.page(pageId)) throw new Error(`flow-ui: unknown page_id ${JSON.stringify(pageId)}`);
        this.pageId = pageId;
        this.emitChange();
    }

    conversationSettings(): FlowUiRecord {
        const settings: FlowUiRecord = {};
        if (!this.document) return settings;
        for (const page of this.document.pages) {
            for (const block of iterBlocks(page.blocks)) {
                if (block.type === 'conversation') return isPlainRecord(block.settings) ? block.settings : settings;
            }
        }
        return settings;
    }

    /** Значение поля ввода: локальная правка приоритетнее проекции state. */
    fieldValue(field: string): unknown {
        if (Object.prototype.hasOwnProperty.call(this.edits, field)) return this.edits[field];
        return valueAtPath(this.state, field);
    }

    /** Одно значение для контрола и отправки. Пустая строка очищает поле, null блокирует ход. */
    calendarValue(block: FlowUiBlock, state = this.state): string | null {
        const current = this.fieldValue(String(block.field));
        const value = current ?? resolvedText(block.default ?? '', state) ?? '';
        if (value === '') return '';
        if (typeof value !== 'string') return null;
        try {
            if (block.type === 'date_input') return plainDay(value) ? value : null;
            return utcInstant(value);
        } catch (error) {
            if (error instanceof RangeError) return null;
            throw error;
        }
    }

    setEdit(field: string, value: unknown): void {
        if (typeof field !== 'string' || field === '') throw new Error('flow-ui: field is required');
        this.edits = { ...this.edits, [field]: value };
        if (this.fieldErrors.has(field)) {
            const remaining = new Set(this.fieldErrors);
            remaining.delete(field);
            this.fieldErrors = remaining;
        }
        this.emitChange();
    }

    /** Обязательные поля без значения после попытки отправить действие. */
    setFieldErrors(fields: Iterable<string>): void {
        this.fieldErrors = new Set(fields);
        this.emitChange();
    }

    setUploading(field: string, active: boolean): void {
        const uploading = new Set(this.uploading);
        if (active) uploading.add(field);
        else uploading.delete(field);
        this.uploading = uploading;
        this.emitChange();
    }

    /** Эфемерное состояние блока (активная вкладка), не входящее в state и ui-action. */
    localState(blockId: string): FlowUiRecord {
        const existing = this.blockLocal.get(blockId);
        if (existing !== undefined) return existing;
        const created: FlowUiRecord = {};
        this.blockLocal.set(blockId, created);
        return created;
    }

    /** Блоки активной страницы, пишущие поле state. */
    inputBlocks(): FlowUiBlock[] {
        const page = this.page(this.pageId);
        const inputs: FlowUiBlock[] = [];
        for (const block of iterBlocks(page?.blocks)) {
            if (block.type === 'slot') {
                for (const child of iterBlocks(this.slots[String(block.block_id)])) {
                    if (writesField(child)) inputs.push(child);
                }
            } else if (writesField(block)) inputs.push(block);
        }
        return inputs;
    }

    /**
     * Значения полей активной страницы для ui-action: непустые значения и явные локальные правки;
     * ``missing`` — обязательные поля без значения.
     */
    collectFields(): CollectFieldsResult {
        const fields: Record<string, unknown> = {};
        const missing = new Set<string>();
        for (const block of this.inputBlocks()) {
            const field = block.field === undefined || block.field === null ? '' : String(block.field);
            const calendar = block.type === 'datetime_input' || block.type === 'date_input';
            const value = calendar ? this.calendarValue(block) : this.fieldValue(field);
            if (calendar && (value === null || this.blockLocal.get(String(block.block_id))?.pendingMinute !== undefined)) {
                missing.add(field);
                continue;
            }
            const empty = isEmptyFieldValue(value);
            if (block.required === true && empty) missing.add(field);
            if (!empty || Object.prototype.hasOwnProperty.call(this.edits, field)) fields[field] = value === undefined ? null : value;
        }
        return { fields, missing };
    }

    clearEdits(fields: Iterable<string>): void {
        const next = { ...this.edits };
        for (const field of fields) delete next[field];
        this.edits = next;
        this.emitChange();
    }

    /** Локальный ход пользователя до первого кадра Task. */
    setPending(pending: PendingMessage | null): void {
        this.pending = pending;
        if (pending) this.deliveryUnconfirmed = false;
        this.emitChange();
    }

    setExecutingDevice(device: string | null): void {
        if (this.executingDevice === device) return;
        this.executingDevice = device;
        this.emitChange();
    }

    get cancellationFailed(): boolean {
        return this._cancelFailedFor === this.activeTaskId && this.taskCancellable;
    }

    showCancellationFailure(taskId: string | null, error: unknown): void {
        if (!taskId || this.activeTaskId !== taskId || !this.taskCancellable) return;
        this._cancelFailedFor = taskId;
        this.setError(error);
    }

    setCancelling(value: boolean): void {
        if (value) {
            if (this.cancellationFailed) this.error = null;
            this._cancelFailedFor = null;
        }
        this.cancelling = value;
        this.emitChange();
    }

    /** Ход занят, включая локальное исполнение между двумя HTTP-стримами. */
    setStreaming(streaming: boolean): void {
        if (this.streaming === streaming) return;
        this.streaming = streaming;
        if (!streaming) this.resumingTaskId = null;
        this.emitChange();
    }

    async whenOnline(signal: AbortSignal): Promise<void> {
        signal.throwIfAborted();
        if (!this.offline) return;
        await new Promise<void>((resolve, reject) => {
            const unsubscribe = this.subscribe(store => {
                if (store.offline) return;
                unsubscribe();
                signal.removeEventListener('abort', cancel);
                resolve();
            });
            function cancel() { unsubscribe(); reject(signal.reason); }
            signal.addEventListener('abort', cancel, { once: true });
        });
    }

    setOffline(offline: boolean): void {
        if (this.offline === offline) return;
        this.offline = offline;
        this.emitChange();
    }

    setError(error: unknown): void {
        this.error = error;
        this.emitChange();
    }

    /** Тестовый state редактора: подстановка шаблонов и условий без Tasks. */
    setState(state: FlowUiRecord): void {
        if (!isPlainRecord(state)) throw new Error('flow-ui: state must be an object');
        this.state = state;
        this.emitChange();
    }

    resetContext(contextId: string | null): void {
        this.contextId = contextId;
        this.revealTaskId = null;
        this.activeTaskId = null;
        this.resumingTaskId = null;
        this.cancelling = false;
        this._cancelFailedFor = null;
        this.executingDevice = null;
        this.pending = null;
        this.deliveryUnconfirmed = false;
        this.checkingDelivery = false;
        this.state = {};
        this.edits = {};
        this.fieldErrors = new Set();
        this.uploading = new Set();
        this.blockLocal = new Map();
        this.slots = {};
        this.error = null;
        this._taskStates.clear();
        this.tasks = createA2ATaskAccumulator();
        if (this.document) this.pageId = null;
        if (this.document) this.setDocument(this.document);
        else this.emitChange();
    }

    task(taskId: string | null): import('../../a2a/a2a-task-accumulator.js').A2aAccumulatedTask | null {
        if (taskId === null || taskId.length === 0) return null;
        const task = this.tasks.tasksById[taskId];
        return task === undefined ? null : task;
    }

    /**
     * Активный Task выполняется: известен, не завершён и не ждёт ввода.
     * Источник — состояние Task, а не открытость HTTP-стрима: после отмены
     * или перезагрузки стрима может не быть, а Task всё ещё выполняется, и наоборот.
     */
    get taskRunning(): boolean {
        if (this.resumingTaskId !== null && this.activeTaskId === this.resumingTaskId) return true;
        const task = this.task(this.activeTaskId);
        const status = task?.status;
        return task !== null && !isSettledTaskState(
            isPlainRecord(status) ? status.state : undefined,
        );
    }

    /**
     * Активный Task можно отменить: он ещё не в terminal-состоянии. Сервер разрешает
     * отмену припаркованных interrupts (`input-required`/`auth-required`/`handback`) —
     * клиентская семантика зеркалит её: волна на client tools или HITL-вопросе остаётся
     * живой работой, которую пользователь вправе прервать каноничным `tasks/cancel`.
     */
    get taskCancellable(): boolean {
        const task = this.task(this.activeTaskId);
        const status = task?.status;
        return task !== null && !isTerminalTaskState(
            isPlainRecord(status) ? status.state : undefined,
        );
    }

    /** Ход ещё идёт: локальный ход до первого кадра Task или выполняющийся Task. */
    get turnActive(): boolean {
        return this.pending !== null || this.taskRunning || this.executingDevice !== null || this.cancelling;
    }

    orderedTasks(): import('../../a2a/a2a-task-accumulator.js').A2aAccumulatedTask[] {
        return this.tasks.taskOrder
            .map((taskId) => this.tasks.tasksById[taskId])
            .filter((task): task is import('../../a2a/a2a-task-accumulator.js').A2aAccumulatedTask => task !== undefined);
    }

    /**
     * Кадр A2A (stream / ListTasks snapshot). Возвращает результат аккумулятора и
     * список декодированных ui-событий кадра, чтобы клиент оповестил подписчиков.
     */
    applyFrame(frame: FlowUiRecord): ApplyFrameResult {
        const applied = applyA2AFrame(this.tasks, frame);
        const uiEvents: FlowUiUiEvent[] = [];
        if (applied.frameKind === 'artifactUpdate') {
            const result = isPlainRecord(frame.result) ? frame.result : undefined;
            const artifactUpdate = result !== undefined && isPlainRecord(result.artifactUpdate) ? result.artifactUpdate : undefined;
            const artifact = recordField(artifactUpdate === undefined ? undefined : artifactUpdate.artifact, 'flow-ui artifact');
            const artifactId = artifact.artifactId;
            if (artifactId === STATE_ARTIFACT_ID) this._foldState();
            if (artifactId === UI_ARTIFACT_ID) {
                const parts = Array.isArray(artifact.parts) ? artifact.parts : [];
                for (const part of parts) {
                    const decoded = decodePart(part);
                    if (decoded.kind !== 'ui') throw new Error('flow-ui: ui artifact part must be a ui event');
                    if (!isUiEvent(decoded.event)) throw new Error('flow-ui: ui event kind required');
                    this._applyUiEvent(decoded.event);
                    uiEvents.push(decoded.event);
                }
            }
        } else if (applied.frameKind === 'task') {
            this._foldState();
            this._foldSlots();
        }
        if (applied.changedTaskId) {
            const task = this.tasks.tasksById[applied.changedTaskId];
            if (task && this.contextId === null) this.contextId = task.contextId;
            if (this.resumingTaskId === applied.changedTaskId && (applied.frameKind === 'statusUpdate' || applied.frameKind === 'task')) {
                this.resumingTaskId = null;
            }
            // Локальный ход живёт, пока сервер не отдал Task-снимок с history: status/artifact
            // кадры не несут сообщение пользователя, и лента потеряла бы его до конца стрима.
            if (this.pending !== null && applied.frameKind === 'task' && task !== undefined && historyHasUserMessage(task.history, this.pending.messageId)) {
                // Ingress уже принял ответ, но snapshot до запуска воркера ещё содержит прежний interrupt.
                if (this.streaming && isPlainRecord(task.status) && isInterruptedTaskState(task.status.state)) {
                    this.resumingTaskId = task.id;
                }
                this.pending = null;
            }
        }
        this.emitChange();
        return { ...applied, uiEvents };
    }

    /** Conversation cards bind to their own turn. The page uses the current projection. */
    taskState(taskId: string): FlowUiRecord {
        return this._taskStates.get(taskId) ?? {};
    }

    private _foldState(): void {
        let state: FlowUiRecord = {};
        this._taskStates.clear();
        for (const task of this.orderedTasks()) {
            const artifact = task.artifactsById[STATE_ARTIFACT_ID];
            if (!artifact || !Array.isArray(artifact.parts)) continue;
            for (const part of artifact.parts) {
                const decoded = decodePart(part);
                if (decoded.kind === 'json') state = decoded.value;
                else if (decoded.kind === 'json_patch') state = applyJsonPatch(state, decoded.operations);
                else throw new Error('flow-ui: state artifact accepts only json snapshot or json patch');
            }
            this._taskStates.set(task.id, state);
        }
        this.state = state;
    }

    private _foldSlots(): void {
        this.slots = {};
        for (const task of this.orderedTasks()) {
            const artifact = task.artifactsById[UI_ARTIFACT_ID];
            if (!artifact || !Array.isArray(artifact.parts)) continue;
            for (const part of artifact.parts) {
                const decoded = decodePart(part);
                if (decoded.kind !== 'ui') throw new Error('flow-ui: ui artifact part must be a ui event');
                if (!isUiEvent(decoded.event)) throw new Error('flow-ui: ui event kind required');
                this._applyUiEvent(decoded.event);
            }
        }
    }

    private _applyUiEvent(event: FlowUiUiEvent): void {
        if (event.kind === 'render') {
            if (event.slot_id === CONVERSATION_SLOT_ID) return;
            const slotId = typeof event.slot_id === 'string' ? event.slot_id : '';
            this.slots = { ...this.slots, [slotId]: event.blocks };
            return;
        }
        // История диалога живёт дольше документа: страница из старого ``ui_navigate`` могла быть
        // удалена в редакторе, тогда переход не выполняется и активная страница не меняется.
        const pageId = typeof event.page_id === 'string' ? event.page_id : null;
        if (pageId !== null && this.page(pageId)) this.pageId = pageId;
    }
}

/** Обход блоков в глубину: section/columns/tabs содержат вложенные списки. */
export function* iterBlocks(blocks: unknown): Generator<FlowUiBlock, void, void> {
    for (const raw of Array.isArray(blocks) ? blocks : []) {
        if (!isBlock(raw)) continue;
        const block = raw;
        yield block;
        if (block.type === 'section') yield* iterBlocks(block.blocks);
        if (block.type === 'columns') {
            for (const column of Array.isArray(block.columns) ? block.columns : []) {
                yield* iterBlocks(isPlainRecord(column) ? column.blocks : []);
            }
        }
        if (block.type === 'tabs') {
            for (const tab of Array.isArray(block.tabs) ? block.tabs : []) {
                yield* iterBlocks(isPlainRecord(tab) ? tab.blocks : []);
            }
        }
    }
}
