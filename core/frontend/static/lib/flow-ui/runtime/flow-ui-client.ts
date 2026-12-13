/**
 * Клиент Flow UI поверх A2A 1.0: interface REST + SendStreamingMessage / ListTasks /
 * SubscribeToTask / CancelTask. Все кадры складываются в ``FlowUIStore``.
 *
 * Подписки: ``on('frame' | 'task' | 'ui' | 'state' | 'error', handler)`` → unsubscribe.
 */

import { SessionCatalog } from './session-page.js';
import { isPlainRecord } from '../../events/payload.js';
import {
    buildClientToolResultsMessage,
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
import type { ClientToolCallSpec, ClientToolResultItem, LLMSelection } from '../../a2a/contract.gen.js';
import {
    consumeA2AStream,
    flowUIIsAbortError,
    isSettledTaskState,
    isTerminalTaskState,
    sendA2ARequest,
    type A2aError,
} from '../../a2a/a2a-stream.js';
import { STATE_ARTIFACT_ID } from '../../a2a/constants.js';
import type { A2aFileSource, A2aUiActionInput } from '../../a2a/a2a-codec.js';
import type { A2aAccumulatedTask } from '../../a2a/a2a-task-accumulator.js';
import type { ApplyFrameResult, FlowUiDocument, FlowUiRecord } from './flow-ui-store.js';
import { frameArtifactId, frameRecord, requireFrame, statusState } from './frame-readers.js';
import { FlowUIStore } from './flow-ui-store.js';
import { taskInterrupt } from './operator-handoff-from-task.js';

const EVENT_TYPES = new Set(['frame', 'task', 'ui', 'state', 'error']);

/** TTL claim'а на сервере — 600s; heartbeat вдесятеро чаще переживает минуты сетевой партиции. */
const CLIENT_TOOLS_CLAIM_HEARTBEAT_MS = 60_000;

export interface ClientToolsInterruptWire {
    kind: 'client_tools';
    question: string;
    calls: ClientToolCallSpec[];
    /**
     * Фаза волны из ``metadata.platform_client_tools`` (I7): awaiting_device — живая
     * проекция ждёт устройство; executing — устройство исполняет; closing — дедлайн
     * закрывает волну синтетикой. События фаз durable, tail видит смену без reload.
     */
    phase: 'awaiting_device' | 'executing' | 'closing';
    device: string | null;
    /** ISO-дедлайн ожидания устройства из metadata парковки (UX-отсчёт, enforcement на сервере). */
    deadlineAt: string | null;
}

/** Исполнитель клиентских инструментов внутри сессии (окно Linnex Agent, вкладка редактора flow). */
export interface ClientToolsHandler {
    /**
     * Уходит в `metadata.device_name` хода: волну desktop-каталога local_* не подхватывает
     * другое устройство. `null` — клиент не desktop-исполнитель (browser-поверхность вроде
     * редактора flow): её волны в индекс устройств не попадают, и local_* этого хода
     * остаются доступны настоящему устройству.
     */
    deviceName: string | null;
    /** Имена client tools, которые клиент исполняет сам; уходят в `metadata.client_tools` хода. */
    clientToolNames?: readonly string[];
    execute(interrupt: ClientToolsInterruptWire, projectId: string | null): Promise<ClientToolResultItem[]>;
}

/** Модель каталога компании для пикера композера. */
export interface FlowUiModelOption {
    selection: LLMSelection;
    label: string;
}

interface RegistryOption {
    value: string;
    label: string;
}

/** Элемент каталога `registry/providers/values` и `registry/models/values`: строка или `{value, label, ...}`. */
function registryOption(item: unknown, kind: string): RegistryOption {
    if (typeof item === 'string' && item !== '') return { value: item, label: item };
    if (isPlainRecord(item) && typeof item.value === 'string' && item.value !== '' && typeof item.label === 'string') {
        return { value: item.value, label: item.label === '' ? item.value : item.label };
    }
    throw new Error(`flow-ui: registry ${kind} item must be a string or {value, label}`);
}

export interface FlowUIClientOptions {
    baseUrl: string;
    flowId?: string;
    embedId?: string;
    branchId?: string | null;
    credentials?: RequestCredentials;
    getHeaders?: () => Promise<Record<string, string>> | Record<string, string>;
    getVariables?: () => Record<string, unknown> | null;
    getBreakpoints?: () => Record<string, boolean> | null;
    store?: FlowUIStore;
    /** Исполнитель локальных инструментов (окно Linnex Agent); в браузере не задаётся. */
    clientTools?: ClientToolsHandler | null;
    /** Модель, выбранная пользователем в композере; `null` — модель компании по умолчанию. */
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
        if (signal.aborted) {
            reject(new DOMException('Aborted', 'AbortError'));
            return;
        }
        const timer = setTimeout(resolve, ms);
        signal.addEventListener('abort', () => {
            clearTimeout(timer);
            reject(new DOMException('Aborted', 'AbortError'));
        }, { once: true });
    });
}

export class FlowUIClient {
    private readonly _clientTools: ClientToolsHandler | null;
    private readonly _getLlmSelection: () => LLMSelection | null;
    private readonly _maxClientToolRounds: number;
    target: { baseUrl: string; flowId: string; embedId: string; branchId: string };
    endpoint: string;
    credentials: RequestCredentials;
    private _getHeaders: () => Promise<Record<string, string>> | Record<string, string>;
    private _getVariables: () => Record<string, unknown> | null;
    private _getBreakpoints: () => Record<string, boolean> | null;
    store: FlowUIStore;
    private _listeners: Map<string, Set<FlowUiClientHandler>>;
    private _streamAbort: AbortController | null;
    private _tailAbort: AbortController | null;
    private _tailTaskId: string;
    disposed: boolean;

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
        this._getHeaders = typeof options.getHeaders === 'function' ? options.getHeaders : () => ({});
        this._getVariables = typeof options.getVariables === 'function' ? options.getVariables : () => null;
        this._getBreakpoints = typeof options.getBreakpoints === 'function' ? options.getBreakpoints : () => null;
        this.store = options.store instanceof FlowUIStore ? options.store : new FlowUIStore();
        this._clientTools = options.clientTools === undefined ? null : options.clientTools;
        this._getLlmSelection = typeof options.getLlmSelection === 'function' ? options.getLlmSelection : () => null;
        this._maxClientToolRounds = typeof options.maxClientToolRounds === 'number' && options.maxClientToolRounds > 0
            ? Math.floor(options.maxClientToolRounds)
            : 50;
        this._listeners = new Map();
        this._streamAbort = null;
        this._tailAbort = null;
        this._tailTaskId = '';
        this.disposed = false;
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

    /**
     * Interface с сервера (viewer, capabilities, look, документ); ``document`` — локальный
     * документ редактора поверх серверного. Существующий ``contextId`` — replay Tasks;
     * без него клиент создаёт новый: A2A принимает contextId от клиента.
     */
    async open({ contextId = null, document = null }: { contextId?: string | null; document?: FlowUiDocument | null } = {}): Promise<FlowUIStore> {
        const hydrateExisting = typeof contextId === 'string' && contextId !== '';
        this.store.resetContext(hydrateExisting ? contextId : createProtocolId('context'));
        const response = await fetch(interfaceUrl(this.target), {
            method: 'GET',
            headers: { Accept: 'application/json', ...(await this._headers()) },
            credentials: this.credentials,
        });
        if (!response.ok) {
            const error: A2aError = new Error(`flow-ui: interface HTTP ${response.status}`);
            error.status = response.status;
            throw error;
        }
        this.store.setInterface(await response.json());
        if (this.disposed) return this.store;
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
        const body = buildSendMessageBody(message, this._turnOptions());
        const abort = new AbortController();
        this._streamAbort = abort;
        this.store.setStreaming(true);
        this.stopTail();
        this.store.setPending({ text, files, action, messageId: message.messageId });
        const fields = action && isPlainRecord(action.fields) ? Object.keys(action.fields) : [];
        let editsCleared = fields.length === 0;
        try {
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
            this.store.setPending(null);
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
        if (this.disposed || this.contextId !== contextId) return null;
        let task = this.store.task(this.store.activeTaskId);
        if (task && this._clientTools !== null && this._clientToolsInterruptOf(task) !== null) {
            task = await this._drainClientToolRounds(task, this._clientTools);
        }
        if (task) this._tailIfOpen(task);
        return task;
    }

    /** Метаданные хода: ветка, переменные хоста, выбор модели и исполнитель локальных инструментов. */
    private _turnOptions() {
        return {
            streaming: true,
            branchId: this.target.branchId,
            variables: this._getVariables(),
            breakpoints: this._getBreakpoints(),
            llmSelection: this._getLlmSelection(),
            deviceName: this._clientTools === null ? null : this._clientTools.deviceName,
            clientTools: this._clientTools?.clientToolNames ?? null,
        };
    }

    get sessions() {
        return new SessionCatalog(this.target, this.credentials, () => this._headers(), this.contextId);
    }

    /** Модели чата, доступные компании: провайдеры каталога и модели каждого провайдера. */
    async listChatModels(): Promise<FlowUiModelOption[]> {
        const providers = await this._registryValues('providers', {});
        const options: FlowUiModelOption[] = [];
        for (const provider of providers) {
            const models = await this._registryValues('models', { provider: provider.value });
            for (const model of models) {
                options.push({
                    selection: { provider: provider.value, model: model.value },
                    label: providers.length > 1 ? `${provider.label} · ${model.label}` : model.label,
                });
            }
        }
        return options;
    }

    private async _registryValues(kind: 'providers' | 'models', query: Record<string, string>): Promise<RegistryOption[]> {
        const params = new URLSearchParams({ capability: 'llm_chat', ...query });
        const response = await fetch(`${flowsRegistryUrl(this.target)}/${kind}/values?${params.toString()}`, {
            method: 'GET',
            headers: { Accept: 'application/json', ...(await this._headers()) },
            credentials: this.credentials,
        });
        if (!response.ok) throw new Error(`flow-ui: registry ${kind} HTTP ${response.status}`);
        const body: unknown = await response.json();
        if (!isPlainRecord(body) || !Array.isArray(body.items)) {
            throw new Error(`flow-ui: registry ${kind} items must be an array`);
        }
        return body.items.map((item: unknown) => registryOption(item, kind));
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

    /** platform_interrupt.body.kind === 'client_tools' у parked Task после завершения стрима. */
    private _clientToolsInterruptOf(task: A2aAccumulatedTask | null | undefined): ClientToolsInterruptWire | null {
        if (task === null || task === undefined) return null;
        const status = task.status;
        if (!isPlainRecord(status)) return null;
        if (statusState(status) !== 'TASK_STATE_INPUT_REQUIRED') return null;
        const message = frameRecord(status.message, 'status.message');
        const metadata = message === undefined ? undefined : frameRecord(message.metadata, 'status.message.metadata');
        const interrupt = metadata === undefined ? undefined : frameRecord(metadata.platform_interrupt, 'platform_interrupt');
        const body = interrupt === undefined ? undefined : frameRecord(interrupt.body, 'platform_interrupt.body');
        if (body === undefined || body.kind !== 'client_tools') return null;
        if (!Array.isArray(body.calls) || body.calls.length === 0) {
            throw new Error('flow-ui: client_tools interrupt requires non-empty calls');
        }
        const calls: ClientToolCallSpec[] = body.calls.map((raw: unknown, index: number) => {
            const spec = frameRecord(raw, `calls[${index}]`);
            if (spec === undefined || typeof spec.tool_call_id !== 'string' || spec.tool_call_id === ''
                || typeof spec.name !== 'string' || spec.name === ''
                || typeof spec.node_id !== 'string' || spec.node_id === '') {
                throw new Error('flow-ui: client_tools call spec requires tool_call_id, name and node_id');
            }
            const args = frameRecord(spec.arguments, `calls[${index}].arguments`);
            return {
                tool_call_id: spec.tool_call_id,
                name: spec.name,
                arguments: args === undefined ? {} : args,
                node_id: spec.node_id,
            };
        });
        const waveMeta = metadata === undefined ? undefined : frameRecord(metadata.platform_client_tools, 'platform_client_tools');
        const phaseRaw = waveMeta?.phase;
        const phase = phaseRaw === 'executing' || phaseRaw === 'closing' ? phaseRaw : 'awaiting_device';
        return {
            kind: 'client_tools',
            question: typeof body.question === 'string' ? body.question : '',
            calls,
            phase,
            device: typeof waveMeta?.device === 'string' && waveMeta.device !== '' ? waveMeta.device : null,
            deadlineAt: typeof waveMeta?.deadline_at === 'string' && waveMeta.deadline_at !== '' ? waveMeta.deadline_at : null,
        };
    }

    /**
     * Припаркованный client_tools interrupt активной задачи — публично для waiting-чипа
     * ленты: браузер без исполнителя показывает, что волна ждёт компьютера пользователя
     * (её подхватывает приложение Linnex Agent).
     */
    parkedClientToolsInterrupt(): ClientToolsInterruptWire | null {
        return this._clientToolsInterruptOf(this.store.task(this.store.activeTaskId));
    }

    /**
     * Цикл «прерывание client_tools → исполнение в мосте → отправка результатов».
     * Каждый раунд — отдельный streaming-ход в ту же durable-сессию.
     */
    /**
     * Server-side хореография исполнителя волны: POST claim/refresh/release в REST-зеркало
     * client-tools. Взаимное исключение с pump'ом устройства (routing.rs) — атомарный
     * claim на сервере: кто первый взял, тот исполняет, второй видит отказ и отступает.
     */
    private async _clientToolsClaimRequest(path: 'claim' | 'refresh' | 'release', taskId: string, deviceName: string) {
        const base = this.target.baseUrl.replace(/\/+$/, '');
        const response = await fetch(`${base}/api/v1/client-tools/${path}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', Accept: 'application/json', ...(await this._headers()) },
            credentials: this.credentials,
            body: JSON.stringify({ task_id: taskId, device_name: deviceName }),
        });
        if (!response.ok) return false;
        const body: unknown = await response.json();
        if (!isPlainRecord(body)) return false;
        if (path === 'claim') return body.granted === true && (body.project_id == null || typeof body.project_id === 'string')
            ? { projectId: body.project_id ?? null } : false;
        if (path === 'refresh') return body.refreshed === true;
        return body.released === true;
    }

    private async _drainClientToolRounds(
        task: A2aAccumulatedTask | null,
        clientTools: ClientToolsHandler,
    ): Promise<A2aAccumulatedTask | null> {
        let current = task;
        const deviceName = clientTools.deviceName;
        const contextId = this.contextId;
        const taskId = this.store.activeTaskId;
        // Устройство-сессии claim'ит волну до исполнения: pump видит живой claim и не трогает
        // волну, а после гибели этого клиента подхватывает её как crash recovery. Heartbeat
        // продлевает claim на время долгих approval-ожиданий; потеря claim'а — чужое исполнение
        // уже идёт, результаты не коммитятся. Отказ или обрыв claim'а на старте — backoff:
        // волна остаётся parked, её подхватит pump после grace-окна.
        let heartbeat: ReturnType<typeof setInterval> | null = null;
        let claimLost = false;
        const claimed = deviceName !== null && taskId !== null && taskId !== ''
            && await this._clientToolsClaimRequest('claim', taskId, deviceName).catch(() => false);
        if (deviceName !== null && !claimed) return current;
        if (claimed && taskId !== null && deviceName !== null) {
            const claimedTaskId = taskId;
            const claimedDevice = deviceName;
            heartbeat = setInterval(() => {
                void this._clientToolsClaimRequest('refresh', claimedTaskId, claimedDevice)
                    .then((refreshed) => {
                        if (!refreshed) claimLost = true;
                    })
                    .catch(() => {
                        // Обрыв heartbeat не теряет claim: TTL 600s переживает минуты партиции,
                        // следующий тик восстановит продление. Потеря фиксируется только явным отказом.
                    });
            }, CLIENT_TOOLS_CLAIM_HEARTBEAT_MS);
        }
        let completed = false;
        try {
            for (let round = 0; round < this._maxClientToolRounds; round += 1) {
                const interrupt = this._clientToolsInterruptOf(current);
                if (interrupt === null) {
                    completed = true;
                    return current;
                }
                if (claimLost || this.disposed || contextId !== this.contextId) return null;
                const results = await clientTools.execute(interrupt, typeof claimed === 'object' ? claimed.projectId : null);
                if (results.length === 0) {
                    throw new Error('flow-ui: client tools handler must resolve with non-empty results');
                }
                if (claimLost || this.disposed || contextId !== this.contextId) return null;
                current = await this._sendClientToolResults(results);
            }
            throw new Error(`flow-ui: client tool rounds exceeded limit ${this._maxClientToolRounds}`);
        } finally {
            if (heartbeat !== null) clearInterval(heartbeat);
            // Release — только при незавершённом drain (сбой исполнения, потеря claim'а):
            // волна остаётся parked и должна отпустить claim для recovery. Завершённая
            // волна ушла из индекса вместе с результатами — release на ней чужой 404,
            // а протухший claim собирает серверный TTL.
            if (claimed && !completed && taskId !== null && deviceName !== null) {
                void this._clientToolsClaimRequest('release', taskId, deviceName).catch(() => {});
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
        const body = buildSendMessageBody(message, this._turnOptions());
        const abort = new AbortController();
        this._streamAbort = abort;
        this.store.setStreaming(true);
        this.stopTail();
        try {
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
        this.applyFrame(frame);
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
