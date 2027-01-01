/**
 * Клиент Flow UI поверх A2A 1.0: interface REST + SendStreamingMessage / ListTasks /
 * SubscribeToTask / CancelTask. Все кадры складываются в ``FlowUIStore``.
 *
 * Подписки: ``on('frame' | 'task' | 'ui' | 'state' | 'error', handler)`` → unsubscribe.
 */

import { randomUuid } from '../../utils/uuid.js';
import { CreatedTaskCatalog } from '../../utils/created-task-catalog.js';
import { DocumentClient } from '../../utils/document-client.js';
import { requestModelPrices } from '../../utils/company-prices.js';
import { chatModelOptions, type ChatModelOption } from '../../components/llm/model-registry.js';
import { readSkillCatalog } from './skill-catalog.js';
import { ClientToolLeases, ClientToolTurn } from '../../a2a/client-tool-leases.js';
import { SessionCatalog } from './session-page.js';
import { PendingDecisions } from './pending-decisions.js';
import { isPlainRecord } from '../../events/payload.js';
import {
    type A2aFileSource, type A2aUiActionInput, type A2aUserMessage, buildClientToolResultsMessage,
    a2aEndpointUrl,
    buildCancelTaskBody,
    type A2aRpcBody,
    buildSendMessageBody,
    buildSubscribeTaskBody,
    buildUserMessage,
    createProtocolId,
    flowsRegistryUrl,
    flowUIShareCollectionUrl,
    interfaceUrl,
    normalizeFlowUIBranchId,
} from '../../a2a/a2a-codec.js';
import { clientToolsInterruptOf, type ClientToolsInterruptWire } from './client-tools-interrupt.js';
import type { ClientToolResultItem, LLMSelection } from '../../a2a/contract.gen.js';
import {
    A2aRejection,
    A2aTransportError,
    consumeA2AStream,
    flowUIIsAbortError,
    isSettledTaskState,
    isTerminalTaskState,
    sendA2ARequest,
    type A2aError,
} from '../../a2a/a2a-stream.js';
import { STATE_ARTIFACT_ID } from '../../a2a/constants.js';
import type { A2aAccumulatedTask } from '../../a2a/a2a-task-accumulator.js';
import { contextTasks, acceptedTask, confirmsTurn } from '../../a2a/a2a-task-queries.js';
import { flushChatStorage } from '../../utils/platform-storage.js';
import { A2aDeliveries, type DeliveryReference } from '../../a2a/a2a-delivery.js';
import { FlowUIStore, type ApplyFrameResult, type FlowUiDocument, type FlowUiInterfaceResponse, type FlowUiRecord } from './flow-ui-store.js';
import { frameArtifactId, requireFrame, statusState } from './frame-readers.js';
import { taskInterrupt } from './operator-handoff-from-task.js';

const REVIEW_TOOL = 'platform_review_tool';
const EVENT_TYPES = new Set(['frame', 'task', 'ui', 'state', 'error']);

/** Исполнитель клиентских инструментов внутри сессии (окно Linnex Agent, вкладка редактора flow). */
export interface ClientToolsHandler {
    /**
     * Уходит в `metadata.device_name` хода: волну desktop-каталога local_* не подхватывает
     * другое устройство. `null` — клиент не desktop-исполнитель (browser-поверхность вроде
     * редактора flow): её волны в индекс устройств не попадают, и local_* этого хода
     * остаются доступны настоящему устройству.
     */
    deviceName: string | null;
    leaseScope?: () => string;
    workspaceRevision?: () => string;
    /** Имена client tools, которые клиент исполняет сам; уходят в `metadata.client_tools` хода. */
    clientToolNames?: readonly string[];
    execute(interrupt: ClientToolsInterruptWire, projectId: string | null, taskId?: string | null, leaseId?: string, signal?: AbortSignal): Promise<ClientToolResultItem[]>;
    cancel?(leaseId: string): Promise<void>;
}

type TurnVariables = Record<string, unknown> | null;
export type TurnVariablesProvider = () => TurnVariables | Promise<TurnVariables>;

interface OpenOptions {
    contextId?: string | null;
    document?: FlowUiDocument | null;
    onCatalog?: ((result: { options: ChatModelOption[] } | { error: unknown }) => void) | undefined;
}

export interface FlowUIClientOptions {
    baseUrl: string;
    deliveryProfile?: string;
    flowId?: string;
    embedId?: string;
    branchId?: string | null;
    credentials?: RequestCredentials;
    getHeaders?: () => Promise<Record<string, string>> | Record<string, string>;
    getVariables?: TurnVariablesProvider;
    getBreakpoints?: () => Record<string, boolean> | null;
    store?: FlowUIStore;
    /** Исполнитель локальных инструментов (окно Linnex Agent); в браузере не задаётся. */
    clientTools?: ClientToolsHandler | null;
    /** Выбор для текущего диалога. `null` оставляет решение за агентом. */
    getLlmSelection?: () => LLMSelection | null;
    /** Потолок раундов «прерывание → исполнение → результаты» подряд (защита от циклов). */
    maxClientToolRounds?: number;
}

export type FlowUiClientEventType = 'frame' | 'task' | 'ui' | 'state' | 'error';
type FlowUiClientHandler = (detail: unknown) => void;

export interface FlowUiSendInput {
    text?: string;
    files?: A2aFileSource[];
    action?: A2aUiActionInput | null;
    taskId?: string | null;
}

function sleep(ms: number, signal: AbortSignal): Promise<void> {
    return new Promise((resolve, reject) => {
        signal.throwIfAborted();
        const timer = setTimeout(() => { signal.removeEventListener('abort', cancel); resolve(); }, ms);
        function cancel() { clearTimeout(timer); reject(signal.reason); }
        signal.addEventListener('abort', cancel, { once: true });
    });
}

export const SHARE_HOURS = 24;

export class FlowUIClient {
    private _deliveries: A2aDeliveries | null;
    private readonly _clientTools: ClientToolsHandler | null;
    private readonly _getLlmSelection: () => LLMSelection | null;
    private readonly _maxClientToolRounds: number;
    target: { baseUrl: string; flowId: string; embedId: string; branchId: string };
    endpoint: string;
    credentials: RequestCredentials;
    readonly decisions: PendingDecisions;
    readonly documents: DocumentClient;
    readonly createdTasks: CreatedTaskCatalog;
    private _getHeaders: () => Promise<Record<string, string>> | Record<string, string>;
    private readonly _getVariables: TurnVariablesProvider;
    private _getBreakpoints: () => Record<string, boolean> | null;
    store: FlowUIStore;
    private _listeners: Map<string, Set<FlowUiClientHandler>> = new Map();
    private _streamAbort: ClientToolTurn | null = null;
    private _tailAbort: AbortController | null = null;
    private _tailTaskId: string = '';
    disposed: boolean = false;

    constructor(options: FlowUIClientOptions) {
        if (!options || typeof options !== 'object') throw new Error('flow-ui: client options required');
        this.target = {
            baseUrl: options.baseUrl,
            flowId: typeof options.flowId === 'string' ? options.flowId : '',
            embedId: typeof options.embedId === 'string' ? options.embedId : '',
            branchId: normalizeFlowUIBranchId(options.branchId),
        };
        this.endpoint = a2aEndpointUrl(this.target);
        this.credentials = options.credentials === 'omit' ? 'omit' : 'include';
        this._deliveries = options.deliveryProfile && !this.target.embedId && this.credentials === 'include'
            ? new A2aDeliveries(options.deliveryProfile) : null;
        this.createdTasks = new CreatedTaskCatalog(this.target.baseUrl, this.credentials, () => this._headers(), () => {
            const viewer = this.store.interface?.viewer;
            return !this.disposed && !this.target.embedId && isPlainRecord(viewer) && viewer.auth_mode === 'platform' && viewer.can_interact === true;
        });
        this.documents = new DocumentClient(this.target.baseUrl, this.credentials, () => this._headers(), () => this.disposed || !!this.target.embedId);
        this._getHeaders = typeof options.getHeaders === 'function' ? options.getHeaders : () => ({});
        this._getVariables = typeof options.getVariables === 'function' ? options.getVariables : () => null;
        this._getBreakpoints = typeof options.getBreakpoints === 'function' ? options.getBreakpoints : () => null;
        this.store = options.store instanceof FlowUIStore ? options.store : new FlowUIStore();
        this.decisions = new PendingDecisions(this.store, this.target.baseUrl, this.credentials, () => this._headers(), () => this.disposed || !!this.target.embedId);
        this._clientTools = options.clientTools === undefined ? null : options.clientTools;
        this._getLlmSelection = typeof options.getLlmSelection === 'function' ? options.getLlmSelection : () => null;
        this._maxClientToolRounds = typeof options.maxClientToolRounds === 'number' && options.maxClientToolRounds > 0
            ? Math.floor(options.maxClientToolRounds)
            : 50;
    }

    get contextId() {
        return this.store.contextId;
    }

    get streaming() {
        return this._streamAbort !== null;
    }

    on(type: string, handler: FlowUiClientHandler): () => void {
        if (!EVENT_TYPES.has(type)) throw new Error(`flow-ui: unknown client event ${JSON.stringify(type)}`);
        if (typeof handler !== 'function') throw new Error('flow-ui: client handler must be a function');
        if (!this._listeners.has(type)) this._listeners.set(type, new Set());
        this._listeners.get(type)?.add(handler);
        return () => {
            this._listeners.get(type)?.delete(handler);
        };
    }

    private _emit(type: string, detail: unknown) {
        const handlers = this._listeners.get(type);
        if (handlers === undefined) return;
        for (const handler of [...handlers]) handler(detail);
    }

    private async _headers(): Promise<Record<string, string>> {
        const headers = await this._getHeaders();
        if (headers === null || typeof headers !== 'object' || Array.isArray(headers)) {
            throw new Error('flow-ui: getHeaders must resolve to a headers object');
        }
        return headers;
    }

    private async _interface(includeSkills = false, signal?: AbortSignal): Promise<FlowUiInterfaceResponse> {
        const url = interfaceUrl(this.target);
        const response = await fetch(includeSkills ? url + (url.includes('?') ? '&' : '?') + 'include_skills=true' : url, {
            signal: signal ?? null,
            method: 'GET',
            headers: { Accept: 'application/json', ...(await this._headers()) },
            credentials: this.credentials,
        });
        if (!response.ok) {
            const error: A2aError = new Error(`flow-ui: interface HTTP ${response.status}`);
            error.status = response.status;
            throw error;
        }
        return response.json();
    }

    async skillCatalog(signal: AbortSignal) {
        const viewer = this.store.interface?.viewer;
        if (!isPlainRecord(viewer) || viewer.auth_mode !== 'platform' || this.target.embedId) {
            throw new Error('flow-ui: a company chat is required');
        }
        const raw = (await this._interface(true, signal)).skill_catalog;
        return readSkillCatalog(raw, this._clientTools?.workspaceRevision?.());
    }

    /** Explicit session, interrupted delivery for this profile, or a new chat. */
    async open({ contextId = null, document = null, onCatalog }: OpenOptions = {}): Promise<FlowUIStore> {
        this.abortStream();
        this.stopTail();
        const face = await this._interface();
        if (this.disposed) return this.store;
        if (!isPlainRecord(face.viewer) || face.viewer.auth_mode !== 'platform' || face.viewer.can_interact !== true) this._deliveries = null;
        const reference = this._deliveries?.pending(contextId);
        const existing = contextId || reference?.contextId;
        this.store.resetContext(existing ?? createProtocolId('context'));
        this.store.setInterface(face);
        const tools = this._clientTools;
        if (tools?.deviceName && tools.leaseScope) {
            await this._leases().recover(tools.leaseScope(), tools.deviceName);
        }
        if (document !== null) this.store.setDocument(document);
        // The interface grants access. History and catalog can now load together,
        // but only publish a selection after the same session has opened.
        await this.syncChatCatalog(onCatalog, existing ? this.hydrate(reference) : null);
        return this.store;
    }

    private _catalogRevision = 0;

    async syncChatCatalog(onCatalog: OpenOptions['onCatalog'], history: Promise<unknown> | null = null) {
        const revision = ++this._catalogRevision;
        const opening = this.contextId;
        const catalog = onCatalog && this.canSelectChatModel
            ? this.listChatModels().then(options => ({ options }), (error: unknown) => ({ error }))
            : null;
        const [, result] = await Promise.all([history, catalog]);
        if (result && !this.disposed && revision === this._catalogRevision && this.contextId === opening && this.canSelectChatModel) {
            onCatalog?.(result);
        }
    }

    /** Последняя по порядку создания задача контекста может требовать подписки. */
    async hydrate(reference?: DeliveryReference | null) {
        const contextId = this.store.contextId;
        if (contextId === null) throw new Error('flow-ui: hydrate requires contextId');
        for await (const task of contextTasks(contextId, body => this._request(body))) {
            if (this.disposed || this.contextId !== contextId) return;
            this.applyFrame({ result: { task } });
        }
        if (this.disposed || this.contextId !== contextId) return;
        if (reference && this._deliveries) {
            if (!confirmsTurn(this.store.task(reference.taskId), reference)) {
                const task = await acceptedTask(reference, body => this._request(body));
                if (this.disposed || this.contextId !== contextId) return;
                if (task) this.applyFrame({ result: { task } });
                else this.store.deliveryUnconfirmed = true;
            }
            this._deliveries.finish(reference);
        }
        const last = this.store.orderedTasks().at(-1);
        if (last) {
            this.store.activeTaskId = last.id;
            this.tail(last.id);
        }
        this.store.emitChange();
    }

    private async _request(body: A2aRpcBody, signal: AbortSignal | null = null) {
        return sendA2ARequest({ url: this.endpoint, body, headers: await this._headers(), credentials: this.credentials, signal });
    }

    /** Кадр A2A из любого источника (stream, tail, voice bridge). */
    applyFrame(frame: FlowUiRecord): ApplyFrameResult | null {
        if (this.disposed) return null;
        const applied = this.store.applyFrame(frame);
        if (applied.frameKind === null) return null;
        this._emit('frame', frame);
        if (applied.frameKind === 'artifactUpdate' && frameArtifactId(frame) === STATE_ARTIFACT_ID) {
            this._emit('state', this.store.state);
        }
        for (const event of applied.uiEvents) this._emit('ui', event);
        if (applied.changedTaskId) {
            this.store.activeTaskId = applied.changedTaskId;
            this._emit('task', this.store.task(applied.changedTaskId));
        }
        return applied;
    }

    /** Ход пользователя — текст с файлами либо действие блока. */
    send(input: FlowUiSendInput = {}): Promise<A2aAccumulatedTask | null> {
        return this._send(input);
    }

    private async _send({ text = '', files = [], action = null, taskId = null }: FlowUiSendInput,
        decisions?: ClientToolResultItem[]): Promise<A2aAccumulatedTask | null> {
        if (this._streamAbort !== null || this.store.cancelling) throw new Error('flow-ui: a turn is already streaming');
        const contextId = this.contextId;
        // Повтор HTTP-запроса на транспорте должен сохранить ту же пару taskId + messageId.
        const active = this.store.task(this.store.activeTaskId);
        const id = taskId ?? (active && taskInterrupt(active) ? active.id : randomUuid());
        const message = decisions ? buildClientToolResultsMessage({ contextId, taskId: id, results: decisions })
            : buildUserMessage({ contextId, taskId: id, text, files, action });
        const abort = new ClientToolTurn();
        this._streamAbort = abort;
        this.store.setStreaming(true);
        if (this.store.error) this.store.setError(null);
        this.stopTail();
        // A reply to a clarification belongs after the existing question until history confirms it.
        const createdTaskId = this.store.task(id) ? null : id;
        if (!decisions) this.store.setPending({ text, files, action, createdTaskId, messageId: message.messageId });
        let deviceTask: string | null = null;
        try {
            const fields = action && isPlainRecord(action.fields) ? Object.keys(action.fields) : [];
            await this._streamMessage(message, abort.signal, fields);
            if (this.disposed || this.contextId !== contextId) return null;
            let task = this.store.task(this.store.activeTaskId);
            if (!abort.signal.aborted && task && this._clientTools && clientToolsInterruptOf(task) && !this.review) {
                if (this._clientTools.deviceName) deviceTask = task.id;
                task = await this._drainClientToolRounds(task, this._clientTools, abort);
            }
            if (task && (!abort.signal.aborted || this.store.taskRunning)) this.tail(task.id);
            return task;
        } catch (error) {
            if (this.disposed || this.contextId !== contextId || abort.signal.aborted) return null;
            this._emit('error', error);
            // Сообщение уже принято. Восстановлением занимается устройство, повтор отправки создаст дубль.
            if (deviceTask) return null;
            this.store.setError(error);
            throw error;
        } finally {
            if (this._streamAbort === abort) {
                if (deviceTask && !abort.leaving && deviceTask === this.store.activeTaskId && !this.store.cancelling && !this.disposed) {
                    const parked = this.store.task(deviceTask);
                    if (parked && clientToolsInterruptOf(parked)) this.tail(parked.id);
                }
                this._streamAbort = null;
                this.store.setStreaming(false);
            }
        }
    }

    /** Потерян первый кадр. Ищем только этот ход, не переигрывая старые действия и не повторяя команду. */
    private async _recoverDelivery(message: A2aUserMessage, signal: AbortSignal): Promise<boolean> {
        const { contextId, messageId } = message;
        const pending = this.store.pending;
        if (!contextId || pending?.messageId !== messageId || contextId !== this.contextId) return false;
        const task = await this.checkDelivery(signal, () => acceptedTask(message, body => this._request(body, signal)));
        if (!task || signal.aborted || this.disposed || contextId !== this.contextId) return false;
        this.applyFrame({ result: { task } });
        return true;
    }

    /** Повторяем только запрос истории. Команды пользователя и оператора не переотправляются. */
    async checkDelivery<T>(signal: AbortSignal, read: () => Promise<T>): Promise<T> {
        this.store.checkingDelivery = true;
        this.store.emitChange();
        try {
            for (let attempt = 0; ; attempt++) {
                if (attempt && !this.store.offline) await sleep(400 * attempt, signal);
                await this.store.whenOnline(signal);
                try {
                    return await read();
                } catch (error) {
                    if (!(error instanceof A2aTransportError) || attempt === 2) throw error;
                }
            }
        } finally {
            this.store.checkingDelivery = false;
            this.store.emitChange();
        }
    }

    private async _streamMessage(message: A2aUserMessage, signal: AbortSignal, fields: string[] = []) {
        let editsCleared = fields.length === 0;
        let accepted = false;
        let reference: DeliveryReference | undefined;
        try {
            const body = buildSendMessageBody(message, await this._turnOptions());
            if (signal.aborted || this.disposed) return;
            const headers = await this._headers();
            if (signal.aborted || this.disposed) return;
            if (this.store.pending?.messageId === message.messageId && this._deliveries) {
                reference = this._deliveries.begin(message);
                const persisted = flushChatStorage();
                if (persisted) await persisted;
                if (signal.aborted || this.disposed) return;
            }
            await consumeA2AStream(
                { url: this.endpoint, body, headers, credentials: this.credentials, signal },
                (frame: unknown) => {
                    if (signal.aborted) return;
                    const record = requireFrame(frame);
                    const applied = this.applyFrame(record);
                    if (applied?.frameKind === 'task' && confirmsTurn(this.store.task(applied.changedTaskId), message)) accepted = true;
                    if (!editsCleared && applied?.frameKind === 'artifactUpdate'
                        && frameArtifactId(record) === STATE_ARTIFACT_ID) {
                        editsCleared = true;
                        this.store.clearEdits(fields);
                    }
                },
            );
            if (!accepted && !signal.aborted && this.store.pending?.messageId === message.messageId) {
                throw new A2aTransportError('flow-ui: stream ended before task acknowledgement');
            }
        } catch (error) {
            if (signal.aborted && flowUIIsAbortError(error)) return;
            if (signal.aborted) throw error;
            if (reference && error instanceof A2aRejection) this._deliveries?.finish(reference);
            if (!(error instanceof A2aTransportError)) throw error;
            if (!accepted && !await this._recoverDelivery(message, signal)) {
                if (reference && !signal.aborted) this._deliveries?.finish(reference);
                throw error;
            }
        } finally {
            if (this.store.pending?.messageId === message.messageId) this.store.setPending(null);
        }
        if (reference && !signal.aborted) this._deliveries?.finish(reference);
    }

    /** Метаданные хода: ветка, переменные хоста, выбор модели и исполнитель локальных инструментов. */
    private async _turnOptions() {
        return {
            streaming: true,
            branchId: this.target.branchId,
            variables: await this._getVariables(),
            breakpoints: this._getBreakpoints(),
            llmSelection: this.canSelectChatModel ? this._getLlmSelection() : null,
            deviceName: this._clientTools === null ? null : this._clientTools.deviceName,
            workspaceRevision: this._clientTools?.workspaceRevision?.() ?? null,
            clientTools: this._canReview ? [...(this._clientTools?.clientToolNames ?? []), REVIEW_TOOL]
                : this._clientTools?.clientToolNames ?? null,
        };
    }

    get sessions() {
        return new SessionCatalog(this.target, this.credentials, () => this._headers(), this.contextId);
    }

    /** Разрешение активной ветки и текущей сессии. */
    get canSelectChatModel(): boolean {
        if (!this.store.interface) return false;
        const { viewer, capabilities } = this.store.interface;
        return !this.target.embedId && isPlainRecord(viewer) && viewer.auth_mode === 'platform'
            && isPlainRecord(capabilities) && capabilities.model_selection === true;
    }

    readonly modelPrices = (companyId: string, userId: string, signal: AbortSignal) =>
        requestModelPrices(this.target.baseUrl, this.credentials, () => this._headers(),
            () => this.canSelectChatModel && !this.disposed, companyId, userId, signal);

    async listChatModels(): Promise<ChatModelOption[]> {
        if (!this.canSelectChatModel) return [];
        const url = `${flowsRegistryUrl(this.target)}/providers/values?capability=llm_chat&include_models=true`;
        const response = await fetch(url, {
            headers: { Accept: 'application/json', ...(await this._headers()) },
            credentials: this.credentials,
        });
        if (!response.ok) throw new Error(`flow-ui: registry HTTP ${response.status}`);
        return chatModelOptions(await response.json());
    }

    /**
     * SubscribeToTask с переподключением. По умолчанию — до settled-состояния Task;
     * ``untilTerminal`` — пока Task ждёт оператора (INPUT_REQUIRED), кадры продолжают идти.
     */
    tail(taskId: string, { untilTerminal = false }: { untilTerminal?: boolean } = {}) {
        if (this._tailTaskId === taskId && this._tailAbort !== null) return;
        const task = this.store.task(taskId);
        if (task && isTerminalTaskState(statusState(task.status))) return;
        this.stopTail();
        const abort = new AbortController();
        this._tailAbort = abort;
        this._tailTaskId = taskId;
        void this._runTail(taskId, abort, untilTerminal);
    }

    private async _runTail(taskId: string, abort: AbortController, untilTerminal: boolean) {
        const settled = (): boolean => {
            const task = this.store.task(taskId);
            const state = statusState(task?.status);
            return untilTerminal || taskInterrupt(task)?.continues ? isTerminalTaskState(state) : isSettledTaskState(state);
        };
        while (!abort.signal.aborted && !settled()) {
            try {
                await this.store.whenOnline(abort.signal);
                await consumeA2AStream(
                    {
                        url: this.endpoint,
                        body: buildSubscribeTaskBody(taskId),
                        headers: await this._headers(),
                        credentials: this.credentials,
                        signal: abort.signal,
                    },
                    (frame: unknown) => {
                        if (!abort.signal.aborted) this.applyFrame(requireFrame(frame));
                    },
                );
            } catch (error) {
                if (flowUIIsAbortError(error)) break;
                this._emit('error', error);
            }
            // Пауза нужна только перед переподключением: сервер закрыл стрим, а Task ещё открыт
            if (abort.signal.aborted || settled()) break;
            try {
                await sleep(800, abort.signal);
            } catch (error) {
                if (flowUIIsAbortError(error)) break;
                throw error;
            }
        }
        if (this._tailAbort === abort) {
            this._tailAbort = null;
            this._tailTaskId = '';
        }
    }

    stopTail() {
        if (this._tailAbort !== null) this._tailAbort.abort();
        this._tailAbort = null;
        this._tailTaskId = '';
    }

    private get _canReview() {
        const viewer = this.store.interface?.viewer;
        return !this.target.embedId && isPlainRecord(viewer) && viewer.auth_mode === 'platform' && viewer.can_interact === true;
    }

    get review() {
        if (!this._canReview) return null;
        const batch = clientToolsInterruptOf(this.store.task(this.store.activeTaskId));
        return batch?.calls.every(call => call.name === REVIEW_TOOL) ? batch.calls : null;
    }

    async decideReview(expected: readonly string[], accepted: boolean) {
        const calls = this.review;
        if (!calls || this.disposed || this._streamAbort || this.store.cancelling || this.store.offline
            || calls.length !== expected.length || calls.some((c, i) => !expected[i] || expected[i] !== c.arguments?.decision_id)) return;
        const results: ClientToolResultItem[] = calls.map(({ tool_call_id }, i) => accepted
            ? { tool_call_id, outcome: 'ok', output: expected[i]! }
            : { tool_call_id, outcome: 'rejected' });
        try {
            await this._send({ taskId: this.store.activeTaskId }, results);
        } catch (error) {
            if (!this.disposed) this.store.setError(error);
        }
    }

    private _handles(interrupt: ClientToolsInterruptWire, tools: ClientToolsHandler): boolean {
        if (interrupt.calls.some(call => call.name === REVIEW_TOOL)) return false;
        if (tools.deviceName || !tools.clientToolNames) return true;
        return interrupt.calls.every(call => tools.clientToolNames?.includes(call.name));
    }

    get clientToolsWaiting(): ClientToolsInterruptWire | null {
        if (this.review) return null;
        const interrupt = clientToolsInterruptOf(this.store.task(this.store.activeTaskId));
        const device = this.store.executingDevice;
        if (interrupt && device) return { ...interrupt, phase: 'executing', device, deadlineAt: null };
        if (interrupt && this._clientTools && this._handles(interrupt, this._clientTools)
            && (!this._clientTools.deviceName || interrupt.phase === 'awaiting_device')) return null;
        return interrupt;
    }

    private _leases() {
        return new ClientToolLeases(this.target.baseUrl, this.credentials, () => this._headers(), error => this._emit('error', error));
    }

    /** Каждый раунд отправляет результаты инструментов новым ходом той же сессии. */
    private async _drainClientToolRounds(
        task: A2aAccumulatedTask | null,
        clientTools: ClientToolsHandler,
        turn: ClientToolTurn,
    ): Promise<A2aAccumulatedTask | null> {
        let current = task;
        const deviceName = clientTools.deviceName;
        const contextId = this.contextId;
        const taskId = this.store.activeTaskId;
        const active = () => !turn.signal.aborted && !this.disposed && contextId === this.contextId
            && taskId === this.store.activeTaskId && this.store.taskCancellable;
        for (let round = 0; ; round += 1) {
            const interrupt = clientToolsInterruptOf(current);
            if (interrupt === null || !this._handles(interrupt, clientTools)) return current;
            if (!active()) return null;
            if (round >= this._maxClientToolRounds) {
                throw new Error(`flow-ui: client tool rounds exceeded limit ${this._maxClientToolRounds}`);
            }
            const lease = deviceName && taskId
                ? await this._leases().claim(taskId, deviceName, clientTools.leaseScope?.(), turn)
                : null;
            if (deviceName !== null && !lease) return null;
            let completed = false;
            const stopLocal = () => { if (lease) void clientTools.cancel?.(lease.payload.lease_id); };
            try {
                if (!active()) return null;
                turn.signal.addEventListener('abort', stopLocal, { once: true });
                let results: ClientToolResultItem[];
                try {
                    if (lease) this.store.setExecutingDevice(deviceName);
                    if (!active()) return null;
                    results = await clientTools.execute(interrupt, lease?.projectId ?? null, taskId, lease?.payload.lease_id, turn.signal);
                } finally {
                    turn.signal.removeEventListener('abort', stopLocal);
                    if (lease && this._streamAbort === turn) this.store.setExecutingDevice(null);
                }
                if (!active()) return null;
                if (results.length === 0) throw new Error('flow-ui: client tools handler must resolve with non-empty results');
                await this._streamMessage(buildClientToolResultsMessage({ contextId, taskId, lease: lease?.payload, results }), turn.signal);
                if (turn.signal.aborted || this.disposed || contextId !== this.contextId) return null;
                current = this.store.task(this.store.activeTaskId);
                completed = true;
            } finally {
                lease?.finish(completed);
            }
        }
    }

    async cancel() {
        if (!this.store.taskCancellable) throw new Error('flow-ui: no cancellable task');
        const taskId = this.store.activeTaskId;
        if (taskId === null || taskId.length === 0) {
            throw new Error('flow-ui: running task has no id');
        }
        const contextId = this.contextId;
        if (this.store.cancelling) return;
        this.store.setCancelling(true);
        const settled = clientToolsInterruptOf(this.store.task(taskId)) ? this._streamAbort?.stopForCancellation() : undefined;
        const current = () => !this.disposed && this.contextId === contextId && this.store.activeTaskId === taskId;
        try {
            const frame = await this._request(buildCancelTaskBody(taskId));
            if (!current()) return;
            if (!isPlainRecord(frame.result) || frame.result.id !== taskId || frame.result.contextId !== contextId
                || !isPlainRecord(frame.result.status) || frame.result.status.state !== 'TASK_STATE_CANCELED') {
                throw new Error('flow-ui: CancelTask must confirm cancellation of the requested Task');
            }
            this.stopTail();
            this.applyFrame({ result: { task: frame.result } });
        } catch (error) {
            if (!current()) return;
            this.store.setError(error);
            this._emit('error', error);
            throw error;
        } finally {
            settled?.();
            if (this.contextId === contextId) this.store.setCancelling(false);
        }
    }

    /** Новый contextId для того же интерфейса; все Tasks и локальные правки сбрасываются. */
    resetContext(contextId = createProtocolId('context')) {
        this.abortStream();
        this.stopTail();
        this.store.resetContext(contextId);
        return this.store.contextId;
    }

    abortStream() {
        if (this._streamAbort === null) return;
        this._streamAbort.abort();
        this.store.setExecutingDevice(null);
        this._streamAbort = null;
        this.store.setStreaming(false);
    }

    async createShare({ permission = 'viewer', redactedPaths = [], expiresInSeconds = SHARE_HOURS * 3600 }: {
        permission?: string;
        redactedPaths?: string[];
        expiresInSeconds?: number;
    } = {}) {
        if (this.store.contextId === null) throw new Error('flow-ui: share requires an open context');
        if (this.target.flowId === '') throw new Error('flow-ui: share requires flowId');
        const contextId = this.store.contextId;
        const headers = await this._headers();
        if (this.disposed || contextId !== this.store.contextId) throw new Error('flow-ui: share context changed');
        const response = await fetch(flowUIShareCollectionUrl(this.target), {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', Accept: 'application/json', ...headers },
            credentials: this.credentials,
            body: JSON.stringify({
                flow_id: this.target.flowId,
                context_id: contextId,
                permission,
                redacted_paths: redactedPaths,
                expires_in_seconds: expiresInSeconds,
            }),
        });
        if (!response.ok) throw new Error(`flow-ui: share create HTTP ${response.status}`);
        return response.json();
    }

    async revokeShare(grantId: unknown) {
        if (typeof grantId !== 'string' || grantId === '') throw new Error('flow-ui: grant_id is required');
        const response = await fetch(`${flowUIShareCollectionUrl(this.target)}/${encodeURIComponent(grantId)}`, {
            method: 'DELETE',
            headers: { ...(await this._headers()) },
            credentials: this.credentials,
        });
        if (!response.ok && response.status !== 404) throw new Error(`flow-ui: share revoke HTTP ${response.status}`);
    }

    dispose() {
        this.disposed = true;
        this.abortStream();
        this.stopTail();
        this._listeners.clear();
    }
}
