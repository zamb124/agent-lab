/**
 * Клиент Flow UI поверх A2A 1.0: interface REST + SendStreamingMessage / ListTasks /
 * SubscribeToTask / CancelTask. Все кадры складываются в ``FlowUIStore``.
 *
 * Подписки: ``on('frame' | 'task' | 'ui' | 'state' | 'error', handler)`` → unsubscribe.
 */

import { DocumentClient } from '../../utils/document-client.js';
import { chatModelOptions, registryValues, type FlowUiModelOption, type RegistryOption } from './model-registry.js';
import { readSkillCatalog } from './skill-catalog.js';
import { finishLease, recoverLeases, rememberLease } from './local-lease-journal.js';
import { SessionCatalog } from './session-page.js';
import { PendingDecisions } from './pending-decisions.js';
import { isPlainRecord } from '../../events/payload.js';
import {
    type A2aFileSource, type A2aUiActionInput, buildClientToolResultsMessage,
    a2aEndpointUrl,
    buildCancelTaskBody,
    buildListTasksBody,
    buildSendMessageBody,
    buildSubscribeTaskBody,
    buildUserMessage,
    createProtocolId,
    flowsRegistryUrl,
    flowUIShareCollectionUrl,
    interfaceUrl,
    normalizeFlowUIBranchId,
} from '../../a2a/a2a-codec.js';
import type { ClientToolLeasePayload } from '../../events/wire/flows.gen.js';
import { clientToolsInterruptOf, type ClientToolsInterruptWire } from './client-tools-interrupt.js';
import type { ClientToolResultItem, LLMSelection } from '../../a2a/contract.gen.js';
import {
    consumeA2AStream,
    flowUIIsAbortError,
    isSettledTaskState,
    isTerminalTaskState,
    sendA2ARequest,
    type A2aError,
} from '../../a2a/a2a-stream.js';
import { STATE_ARTIFACT_ID } from '../../a2a/constants.js';
import type { A2aAccumulatedTask } from '../../a2a/a2a-task-accumulator.js';
import { FlowUIStore, type ApplyFrameResult, type FlowUiDocument, type FlowUiInterfaceResponse, type FlowUiRecord } from './flow-ui-store.js';
import { frameArtifactId, frameRecord, requireFrame, statusState } from './frame-readers.js';
import { taskInterrupt } from './operator-handoff-from-task.js';

const EVENT_TYPES = new Set(['frame', 'task', 'ui', 'state', 'error']);

/** TTL claim'а на сервере — 600s; heartbeat вдесятеро чаще переживает минуты сетевой партиции. */
const CLIENT_TOOLS_CLAIM_HEARTBEAT_MS = 60_000;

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
    execute(interrupt: ClientToolsInterruptWire, projectId: string | null, taskId?: string | null): Promise<ClientToolResultItem[]>;
}

type TurnVariables = Record<string, unknown> | null;
export type TurnVariablesProvider = () => TurnVariables | Promise<TurnVariables>;

export interface FlowUIClientOptions {
    baseUrl: string;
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

export class FlowUIClient {
    private readonly _clientTools: ClientToolsHandler | null;
    private readonly _getLlmSelection: () => LLMSelection | null;
    private readonly _maxClientToolRounds: number;
    target: { baseUrl: string; flowId: string; embedId: string; branchId: string };
    endpoint: string;
    credentials: RequestCredentials;
    readonly decisions: PendingDecisions;
    readonly documents: DocumentClient;
    private _getHeaders: () => Promise<Record<string, string>> | Record<string, string>;
    private readonly _getVariables: TurnVariablesProvider;
    private _getBreakpoints: () => Record<string, boolean> | null;
    store: FlowUIStore;
    private _listeners: Map<string, Set<FlowUiClientHandler>> = new Map();
    private _streamAbort: AbortController | null = null;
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

    /**
     * Interface с сервера (viewer, capabilities, look, документ); ``document`` — локальный
     * документ редактора поверх серверного. Существующий ``contextId`` — replay Tasks;
     * без него клиент создаёт новый: A2A принимает contextId от клиента.
     */
    async open({ contextId = null, document = null }: { contextId?: string | null; document?: FlowUiDocument | null } = {}): Promise<FlowUIStore> {
        const hydrateExisting = typeof contextId === 'string' && contextId !== '';
        this.store.resetContext(hydrateExisting ? contextId : createProtocolId('context'));
        this.store.setInterface(await this._interface());
        if (this.disposed) return this.store;
        const tools = this._clientTools;
        if (tools?.deviceName && tools.leaseScope) {
            await recoverLeases(tools.leaseScope(), tools.deviceName, async lease => {
                await this._clientToolsClaimRequest('release', lease, await this._headers());
            });
            if (this.disposed) return this.store;
        }
        if (document !== null) this.store.setDocument(document);
        if (hydrateExisting) await this.hydrate();
        return this.store;
    }

    /**
     * ListTasks по контексту; незавершённый последний Task продолжает стримить через SubscribeToTask.
     *
     * Контракт I1: сервер возвращает Tasks контекста в порядке создания
     * (created_at ASC, task_id ASC) — лента собирается в порядке ответа,
     * `orderedTasks().at(-1)` после hydrate — последний хронологический ход.
     * Клиент не пересортировывает: дубль task_id между страницами — ошибка протокола.
     */
    async hydrate() {
        const contextId = this.store.contextId;
        if (contextId === null) throw new Error('flow-ui: hydrate requires contextId');
        const seenTaskIds = new Set<string>();
        let pageToken = '';
        do {
            const frame = await sendA2ARequest({
                url: this.endpoint,
                body: buildListTasksBody({ contextId, pageToken }),
                headers: await this._headers(),
                credentials: this.credentials,
            });
            if (this.disposed || contextId !== this.contextId) return;
            const result = frameRecord(frame.result, 'ListTasks result');
            if (result === undefined || !Array.isArray(result.tasks)) {
                throw new Error('flow-ui: ListTasks result.tasks must be an array');
            }
            for (const task of result.tasks) {
                if (!isPlainRecord(task)) {
                    throw new Error('flow-ui: ListTasks task must be an object');
                }
                const taskId = typeof task.id === 'string' ? task.id : '';
                if (taskId === '' || seenTaskIds.has(taskId)) {
                    throw new Error('flow-ui: ListTasks returned duplicate task');
                }
                seenTaskIds.add(taskId);
                this.applyFrame({ result: { task } });
            }
            const nextPageToken = result.nextPageToken;
            if (nextPageToken === undefined || nextPageToken === null || nextPageToken === '') {
                pageToken = '';
            } else if (typeof nextPageToken !== 'string') {
                throw new Error('flow-ui: ListTasks nextPageToken must be a string');
            } else {
                pageToken = nextPageToken;
            }
        } while (pageToken !== '');
        const last = this.store.orderedTasks().at(-1);
        if (last) {
            this.store.activeTaskId = last.id;
            this._tailIfOpen(last);
        }
        this.store.emitChange();
    }

    /** Незавершённый Task или Task, ждущий оператора/OAuth/handoff, дочитывается после закрытия стрима. */
    private _tailIfOpen(task: A2aAccumulatedTask) {
        const state = statusState(task.status);
        const interrupt = taskInterrupt(task);
        if (interrupt !== null && interrupt.continues) {
            if (!isTerminalTaskState(state)) this.tail(task.id, { untilTerminal: true });
            return;
        }
        if (!isSettledTaskState(state)) this.tail(task.id);
    }

    /** Кадр A2A из любого источника (stream, tail, voice bridge). */
    applyFrame(frame: FlowUiRecord): ApplyFrameResult | null {
        if (this.disposed) return null;
        const applied = this.store.applyFrame(frame);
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
    async send({ text = '', files = [], action = null, taskId = null }: FlowUiSendInput = {}): Promise<A2aAccumulatedTask | null> {
        if (this._streamAbort !== null) throw new Error('flow-ui: a turn is already streaming');
        const contextId = this.contextId;
        const message = buildUserMessage({ contextId, taskId, text, files, action });
        const abort = new AbortController();
        this._streamAbort = abort;
        this.store.setStreaming(true);
        this.stopTail();
        this.store.setPending({ text, files, action, messageId: message.messageId });
        const fields = action && isPlainRecord(action.fields) ? Object.keys(action.fields) : [];
        let editsCleared = fields.length === 0;
        try {
            const body = buildSendMessageBody(message, await this._turnOptions());
            if (abort.signal.aborted || this.disposed) return null;
            await consumeA2AStream(
                { url: this.endpoint, body, headers: await this._headers(), credentials: this.credentials, signal: abort.signal },
                (frame: unknown) => {
                    if (abort.signal.aborted) return;
                    const record = requireFrame(frame);
                    const applied = this.applyFrame(record);
                    if (!editsCleared && applied?.frameKind === 'artifactUpdate'
                        && frameArtifactId(record) === STATE_ARTIFACT_ID) {
                        editsCleared = true;
                        this.store.clearEdits(fields);
                    }
                },
            );
        } catch (error) {
            if (this.contextId !== contextId) return null;
            if (!flowUIIsAbortError(error)) {
                this.store.setError(error);
                this._emit('error', error);
                throw error;
            }
        } finally {
            if (this.store.pending?.messageId === message.messageId) this.store.setPending(null);
            if (this._streamAbort === abort) {
                this._streamAbort = null;
                this.store.setStreaming(false);
            }
        }
        if (this.disposed || this.contextId !== contextId) return null;
        let task = this.store.task(this.store.activeTaskId);
        if (task && this._clientTools !== null && clientToolsInterruptOf(task) !== null) {
            task = await this._drainClientToolRounds(task, this._clientTools);
        }
        if (task) this._tailIfOpen(task);
        return task;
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
            clientTools: this._clientTools?.clientToolNames ?? null,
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

    async listChatModels(): Promise<FlowUiModelOption[]> {
        if (!this.canSelectChatModel) return [];
        return chatModelOptions((kind, query) => this._registryValues(kind, query));
    }

    private async _registryValues(kind: 'providers' | 'models', query: Record<string, string>): Promise<RegistryOption[]> {
        const params = new URLSearchParams({ capability: 'llm_chat', ...query });
        const response = await fetch(`${flowsRegistryUrl(this.target)}/${kind}/values?${params.toString()}`, {
            method: 'GET',
            headers: { Accept: 'application/json', ...(await this._headers()) },
            credentials: this.credentials,
        });
        if (!response.ok) throw new Error(`flow-ui: registry ${kind} HTTP ${response.status}`);
        return registryValues(await response.json(), kind);
    }

    /**
     * SubscribeToTask с переподключением. По умолчанию — до settled-состояния Task;
     * ``untilTerminal`` — пока Task ждёт оператора (INPUT_REQUIRED), кадры продолжают идти.
     */
    tail(taskId: string, { untilTerminal = false }: { untilTerminal?: boolean } = {}) {
        if (this._tailTaskId === taskId && this._tailAbort !== null) return;
        this.stopTail();
        const abort = new AbortController();
        this._tailAbort = abort;
        this._tailTaskId = taskId;
        void this._runTail(taskId, abort, untilTerminal);
    }

    private async _runTail(taskId: string, abort: AbortController, untilTerminal: boolean) {
        const settled = (): boolean => {
            const status = this.store.task(taskId)?.status;
            const state = statusState(status);
            return untilTerminal ? isTerminalTaskState(state) : isSettledTaskState(state);
        };
        while (!abort.signal.aborted && !settled()) {
            try {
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

    /**
     * Припаркованный client_tools interrupt активной задачи — публично для waiting-чипа
     * ленты: браузер без исполнителя показывает, что волна ждёт компьютера пользователя
     * (её подхватывает приложение Linnex Agent).
     */
    parkedClientToolsInterrupt(): ClientToolsInterruptWire | null {
        return clientToolsInterruptOf(this.store.task(this.store.activeTaskId));
    }

    /**
     * Server-side хореография исполнителя волны: POST claim/refresh/release в REST-зеркало
     * client-tools. Взаимное исключение с pump'ом устройства (routing.rs) — атомарный
     * claim на сервере: кто первый взял, тот исполняет, второй видит отказ и отступает.
     */
    private async _clientToolsClaimRequest(path: 'claim' | 'refresh' | 'release', lease: ClientToolLeasePayload, headers: Record<string, string>): Promise<boolean | { projectId: string | null }> {
        const base = this.target.baseUrl.replace(/\/+$/, '');
        const response = await fetch(`${base}/api/v1/client-tools/${path}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', Accept: 'application/json', ...headers },
            credentials: this.credentials,
            // Reload can immediately follow an interrupted local action. Only the
            // release may outlive the page, never a new claim or a lease renewal.
            keepalive: path === 'release',
            body: JSON.stringify(lease),
        });
        if (!response.ok) throw new Error(`client-tools/${path}: HTTP ${response.status}`);
        const body: unknown = await response.json();
        if (!isPlainRecord(body)) throw new Error('Invalid client tool lease response');
        if (path === 'claim') {
            if (body.granted !== true) return false;
            const projectId = body.project_id;
            if (projectId === null || (typeof projectId === 'string' && projectId.trim())) return { projectId };
            await this._clientToolsClaimRequest('release', lease, headers);
            return false;
        }
        if (path === 'refresh') return body.refreshed === true;
        if (typeof body.released !== 'boolean') throw new Error('Invalid client tool release response');
        return body.released;
    }

    /** Каждый раунд отправляет результаты инструментов новым ходом той же сессии. */
    private async _drainClientToolRounds(
        task: A2aAccumulatedTask | null,
        clientTools: ClientToolsHandler,
    ): Promise<A2aAccumulatedTask | null> {
        let current = task;
        const deviceName = clientTools.deviceName;
        const contextId = this.contextId;
        const taskId = this.store.activeTaskId;
        for (let round = 0; ; round += 1) {
            const interrupt = clientToolsInterruptOf(current);
            if (interrupt === null) return current;
            if (this.disposed || contextId !== this.contextId) return null;
            if (round >= this._maxClientToolRounds) {
                throw new Error(`flow-ui: client tool rounds exceeded limit ${this._maxClientToolRounds}`);
            }
            // Пока устройство продлевает аренду, другие исполнители пропускают волну.
            let heartbeat: ReturnType<typeof setInterval> | null = null;
            let claimLost = false;
            const lease = deviceName !== null && taskId ? {
                task_id: taskId, device_name: deviceName, lease_id: createProtocolId('lease'),
            } : null;
            // Prepare authorization before execution. A pagehide handler cannot wait for IPC.
            const headers = lease ? await this._headers() : {};
            const scope = lease && clientTools.leaseScope?.();
            if (scope && lease) rememberLease(scope, lease);
            const claimed = lease && await this._clientToolsClaimRequest('claim', lease, headers).catch(() => null);
            if (deviceName !== null && !claimed) {
                if (scope && lease) finishLease(lease, claimed === false);
                return current;
            }
            const relinquish = () => {
                if (heartbeat !== null) clearInterval(heartbeat);
                if (!lease || !claimed || claimLost) return;
                claimLost = true;
                void this._clientToolsClaimRequest('release', lease, headers)
                    .then(
                        () => { if (scope) finishLease(lease, true); },
                        () => { if (scope) finishLease(lease, false); },
                    );
            };
            if (claimed && lease) {
                globalThis.addEventListener?.('pagehide', relinquish, { once: true });
                heartbeat = setInterval(() => {
                    void this._clientToolsClaimRequest('refresh', lease, headers)
                        .then((refreshed) => {
                            if (!refreshed) {
                                claimLost = true;
                                if (scope) finishLease(lease, true);
                            }
                        })
                        .catch(() => {
                            // Обрыв heartbeat не теряет claim: TTL 600s переживает минуты партиции,
                            // следующий тик восстановит продление. Потеря фиксируется только явным отказом.
                        });
                }, CLIENT_TOOLS_CLAIM_HEARTBEAT_MS);
            }
            let completed = false;
            try {
                if (this.disposed || contextId !== this.contextId) return null;
                const results = await clientTools.execute(interrupt, claimed && typeof claimed === 'object' ? claimed.projectId : null, taskId);
                if (results.length === 0) {
                    throw new Error('flow-ui: client tools handler must resolve with non-empty results');
                }
                if (claimLost || this.disposed || contextId !== this.contextId) return null;
                current = await this._sendClientToolResults(results);
                completed = true;
            } finally {
                if (heartbeat !== null) clearInterval(heartbeat);
                globalThis.removeEventListener?.('pagehide', relinquish);
                if (completed && scope && lease) finishLease(lease, true);
                if (!completed) relinquish();
            }
        }
    }

    private async _sendClientToolResults(results: ClientToolResultItem[]): Promise<A2aAccumulatedTask | null> {
        if (this._streamAbort !== null) throw new Error('flow-ui: a turn is already streaming');
        const message = buildClientToolResultsMessage({
            contextId: this.store.contextId,
            taskId: this.store.activeTaskId,
            results,
        });
        const abort = new AbortController();
        this._streamAbort = abort;
        this.store.setStreaming(true);
        this.stopTail();
        try {
            const body = buildSendMessageBody(message, await this._turnOptions());
            if (abort.signal.aborted || this.disposed) return null;
            await consumeA2AStream(
                { url: this.endpoint, body, headers: await this._headers(), credentials: this.credentials, signal: abort.signal },
                (frame: unknown) => {
                    if (!abort.signal.aborted) this.applyFrame(requireFrame(frame));
                },
            );
        } catch (error) {
            if (!flowUIIsAbortError(error)) {
                this.store.setError(error);
                this._emit('error', error);
                throw error;
            }
        } finally {
            if (this._streamAbort === abort) {
                this._streamAbort = null;
                this.store.setStreaming(false);
            }
        }
        if (this.disposed || abort.signal.aborted) return null;
        const nextTask = this.store.task(this.store.activeTaskId);
        if (nextTask) this._tailIfOpen(nextTask);
        return nextTask;
    }

    async cancel() {
        if (!this.store.taskCancellable) throw new Error('flow-ui: no cancellable task');
        const taskId = this.store.activeTaskId;
        if (taskId === null || taskId.length === 0) {
            throw new Error('flow-ui: running task has no id');
        }
        const frame = await sendA2ARequest({
            url: this.endpoint,
            body: buildCancelTaskBody(taskId),
            headers: await this._headers(),
            credentials: this.credentials,
        });
        if (!isPlainRecord(frame.result) || frame.result.id !== taskId) {
            throw new Error('flow-ui: CancelTask must return the requested Task');
        }
        this.applyFrame({ result: { task: frame.result } });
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
        this._streamAbort = null;
        this.store.setStreaming(false);
    }

    async createShare({ permission = 'viewer', redactedPaths = [], expiresInSeconds = 86_400 }: {
        permission?: string;
        redactedPaths?: string[];
        expiresInSeconds?: number;
    } = {}) {
        if (this.store.contextId === null) throw new Error('flow-ui: share requires an open context');
        if (this.target.flowId === '') throw new Error('flow-ui: share requires flowId');
        const response = await fetch(flowUIShareCollectionUrl(this.target), {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', Accept: 'application/json', ...(await this._headers()) },
            credentials: this.credentials,
            body: JSON.stringify({
                flow_id: this.target.flowId,
                context_id: this.store.contextId,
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
