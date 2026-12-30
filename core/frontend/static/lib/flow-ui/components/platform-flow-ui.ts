/**
 * ``<platform-flow-ui>`` — единственный хост интерфейса flow: SPA-чат, drawer/panel embed,
 * shared session, панель выполнения редактора, HITL оператора. Транспорт — ``FlowUIClient``,
 * состояние — ``FlowUIStore``; страницы рендерит ``<flow-ui-page>``, ленту — ``<flow-ui-conversation>``.
 *
 * Внешний контракт: атрибуты ``flow-id``/``branch-id``/``embed-id``/``context-id``/``base-url``/``display``/
 * ``profile``/``theme``/``locale``/``readonly``/``credentials``/``work-item-id``/``company-id``/``voice-base-url``/
 * ``platform-ui-origin``/``assistant-title``/``model-picker``; свойства ``initialDocument``, ``interactionPolicy``,
 * ``getRequestHeaders``, ``getExtraMetadataVariables``, ``getBreakpoints``, ``clientToolsHandler``; методы ``startNewContext``, ``cancelActiveTask``,
 * ``navigate``, ``applyA2AFrame``, ``createShare``, ``revokeShare``, ``stopVoice``, ``toggleVoiceSession``;
 * события ``flow-ui-opening``/``flow-ui-ready``/``flow-ui-error``/``flow-ui-a2a-frame``/``flow-ui-submit-start``/``flow-ui-submit-end``/
 * ``flow-ui-state-changed``/``flow-ui-navigation``/``flow-ui-file-progress``/``flow-ui-share-created``/
 * ``flow-ui-share-revoked``/``flow-ui-identity-changed``/``flow-ui-drawer-*``/``flow-ui-stop-voice``/
 * ``flow-ui-open-observability``/``browser-preview-open``.
 */

import { platformAbsoluteUrl } from '../../events/effects/embed-request-helpers.js';
import { recordField } from '../../events/payload.js';
import { LitElement, html, nothing, type PropertyValues, type TemplateResult } from 'lit';
import { getPlatformBrandBootstrap } from '../../utils/platform-brand.js';
import { stopStreamTtsPlayback } from '../../voice/stream-tts-registry.js';
import type { VoiceAgentBridge } from '../../voice/voice-agent-bridge.js';
import type { VoiceMediaSession } from '../../voice/voice-media-session.js';
import { normalizeFlowUIBranchId } from '../../a2a/a2a-codec.js';
import { flowUIIsAbortError } from '../../a2a/a2a-stream.js';
import type { LLMSelection } from '../../a2a/contract.gen.js';
import { hostIdentityImageSrc } from '../runtime/agent-identity-image.js';
import { chatProfileKey, persistLlmSelection, storedLlmSelection, type ChatPreference } from '../../components/llm/llm-selection.js';
import { sessionFiles } from '../runtime/conversation.js';
import './flow-ui-memory-brains.js';
import './flow-ui-skills.js';
import { memoryActivityOfTasks, memoryBanksOfInterface } from '../runtime/memory-activity.js';
import { selectedModelOption, type ChatModelOption } from '../../components/llm/model-registry.js';
import { FlowUIClient, type ClientToolsHandler, type FlowUiSendInput, type TurnVariablesProvider } from '../runtime/flow-ui-client.js';
import { openFlowUIBrowserPreview } from '../runtime/browser-preview.js';
import { uploadSessionFiles } from '../runtime/session-file-upload.js';
import { FlowUIStore, type FlowUiBlock, type FlowUiDocument, type FlowUiHostLike, type FlowUiPage, type FlowUiRecord, type FlowUiRenderContext } from '../runtime/flow-ui-store.js';
import type { FlowUIConversationSettings } from '../../events/wire/flows.gen.js';
import type { ConversationDrafts } from './flow-ui-conversation.js';
import { FlowUIHitlTransport, operatorTurnFromAction } from '../runtime/hitl-transport.js';
import { operatorHandoffFromTasks } from '../runtime/operator-handoff-from-task.js';
import { resolvedText } from '../runtime/templating.js';
import { deriveTurnToasts } from '../runtime/turn-activity.js';
import { emitDrawerMoveStart } from '../shell/drawer-move.js';
import { resolveFlowUITheme } from '../shell/resolve-theme.js';
import { flowUIText, resolveFlowUILocale } from '../utils/text.js';
import { flowUIVoiceSessionReady, stopFlowUIVoiceSession, toggleFlowUIVoiceSession } from '../voice/coordinator.js';
import { platformFlowUIStyles } from './platform-flow-ui.styles.js';
import {
    EDITING_CAPABILITIES, fileSources, flowRecord, observeFlowNetwork, presentText,
    resolveAssistantName,
} from './platform-flow-ui-helpers.js';
import type { FlowUiInteractionPolicy, FlowUiStatus, HitlMode } from './platform-flow-ui-helpers.js';
import { pageFillsViewport } from './flow-ui-page.js';
import { buildFlowUiBlockContext } from './platform-flow-ui-block-context.js';
import './flow-ui-conversation.js';
import './flow-ui-error-boundary.js';
import './flow-ui-turn-toasts.js';
import './flow-ui-files-panel.js';
import { renderWaitingBanner } from './flow-ui-waiting-banner.js';
import './flow-ui-task-controls.js';
import { keyed } from 'lit/directives/keyed.js';
import './flow-ui-share-menu.js';
import './flow-ui-drawer-controls.js';
import './flow-ui-run-trace.js';
import '../../components/platform-agent-plan.js';

import '../../components/platform-work-item-badge.js';

export type { FlowUiInteractionPolicy } from './platform-flow-ui-helpers.js';

export class PlatformFlowUI extends LitElement {
    conversationDrafts?: ConversationDrafts | undefined;
    declare flowId: string;
    declare branchId: string;
    declare embedId: string;
    declare contextId: string;
    declare baseUrl: string;
    declare display: string;
    declare profile: string;
    declare theme: string;
    declare locale: string;
    declare initialDocument: FlowUiDocument | null;
    declare readonly: boolean;
    declare credentials: string;
    declare workItemId: string;
    declare interactionPolicy: FlowUiInteractionPolicy | null;
    declare drawerExpanded: boolean;
    declare companyId: string;
    declare userId: string;
    declare voiceBaseUrl: string;
    declare platformUiOrigin: string;
    declare getRequestHeaders: (() => Promise<Record<string, string>> | Record<string, string>) | null;
    declare getExtraMetadataVariables: TurnVariablesProvider | null;
    declare getBreakpoints: (() => Record<string, boolean> | null) | null;
    declare assistantTitle: string;
    declare editing: boolean;
    declare selectedBlockId: string;
    declare pageId: string;
    declare sampleState: FlowUiRecord | null;
    declare voiceSessionActive: boolean;
    declare renderVoicePrice?: (companyId: string, providers: FlowUiRecord | null) => TemplateResult;
    declare modelPicker: boolean;
    declare _status: FlowUiStatus;
    declare modelOptions: ChatModelOption[];
    declare llmSelection: ChatPreference;
    store: FlowUIStore = new FlowUIStore();
    client: FlowUIClient | null = null;
    /** Исполнитель локальных инструментов (окно Linnex Agent): flow-ui передаёт его внутреннему FlowUIClient. */
    clientToolsHandler: ClientToolsHandler | null = null;
    private _error: unknown = null;
    private _hitl: FlowUIHitlTransport | null = null;
    private _generation: number = 0;
    _voiceMedia: VoiceMediaSession | null = null;
    _voiceBridge: VoiceAgentBridge | null = null;
    private _unsubscribeStore: () => boolean;
    private _unsubscribeNetwork?: () => void;
    private _themeObserver: MutationObserver | null = null;
    private _onDrawerPointerDown: (event: PointerEvent) => void;

    static override properties = {
        flowId: { type: String, attribute: 'flow-id' },
        branchId: { type: String, attribute: 'branch-id' },
        embedId: { type: String, attribute: 'embed-id' },
        contextId: { type: String, attribute: 'context-id' },
        baseUrl: { type: String, attribute: 'base-url' },
        display: { type: String, reflect: true },
        profile: { type: String, reflect: true },
        theme: { type: String, reflect: true },
        locale: { type: String },
        initialDocument: { attribute: false },
        readonly: { type: Boolean, reflect: true },
        credentials: { type: String },
        workItemId: { type: String, attribute: 'work-item-id' },
        interactionPolicy: { attribute: false },
        drawerExpanded: { type: Boolean, attribute: 'drawer-expanded', reflect: true },
        companyId: { type: String, attribute: 'company-id' },
        userId: { type: String, attribute: 'user-id' },
        voiceBaseUrl: { type: String, attribute: 'voice-base-url' },
        platformUiOrigin: { type: String, attribute: 'platform-ui-origin' },
        getRequestHeaders: { attribute: false },
        getExtraMetadataVariables: { attribute: false },
        getBreakpoints: { attribute: false },
        assistantTitle: { type: String, attribute: 'assistant-title' },
        editing: { type: Boolean, reflect: true },
        selectedBlockId: { type: String, attribute: 'selected-block-id' },
        pageId: { type: String, attribute: 'page-id' },
        sampleState: { attribute: false },
        voiceSessionActive: { state: true },
        renderVoicePrice: { attribute: false },
        modelPicker: { type: Boolean, attribute: 'model-picker' },
        _status: { state: true },
        modelOptions: { state: true },
        llmSelection: { state: true },
    };

    static override styles = platformFlowUIStyles;

    constructor() {
        super();
        this.flowId = '';
        this.branchId = 'default';
        this.embedId = '';
        this.contextId = '';
        this.baseUrl = '';
        this.display = 'page';
        this.profile = 'spa';
        this.theme = 'auto';
        this.locale = 'auto';
        this.initialDocument = null;
        this.readonly = false;
        this.credentials = 'include';
        this.workItemId = '';
        this.interactionPolicy = null;
        this.drawerExpanded = false;
        this.companyId = '';
        this.userId = '';
        this.voiceBaseUrl = '';
        this.platformUiOrigin = '';
        this.getRequestHeaders = null;
        this.getExtraMetadataVariables = null;
        this.assistantTitle = '';
        this.editing = false;
        this.selectedBlockId = '';
        this.pageId = '';
        this.sampleState = null;
        this.voiceSessionActive = false;
        this.modelPicker = false;
        this.modelOptions = [];
        this.llmSelection = null;
        this._status = 'idle';
        this._unsubscribeStore = this.store.subscribe(() => this._onStoreChange());
        this._onDrawerPointerDown = (event: PointerEvent) => {
            if (this.display !== 'drawer') return;
            if (!event.composedPath().some((node) => node instanceof Element && node.classList.contains('topbar'))) return;
            emitDrawerMoveStart(this, event);
        };
    }

    override connectedCallback() {
        super.connectedCallback();
        this.addEventListener('pointerdown', this._onDrawerPointerDown);
        this._unsubscribeNetwork = observeFlowNetwork(this);
        if (typeof MutationObserver !== 'undefined' && globalThis.document?.documentElement) {
            this._themeObserver = new MutationObserver(() => this.requestUpdate());
            this._themeObserver.observe(globalThis.document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
        }
        if (!this.editing) queueMicrotask(() => this._start());
    }

    override disconnectedCallback() {
        this.removeEventListener('pointerdown', this._onDrawerPointerDown);
        this._unsubscribeNetwork?.();
        this._themeObserver?.disconnect();
        this._themeObserver = null;
        this._generation += 1;
        this._dispose();
        super.disconnectedCallback();
    }

    /** Холст редактора получает документ и данные до отрисовки, без второго обновления и сети. */
    protected override willUpdate(changed: PropertyValues<this>) {
        if (!this.editing) return;
        if (this.initialDocument === null) throw new Error('platform-flow-ui: editing requires initialDocument');
        const opening = this._status !== 'ready';
        if (opening || changed.has('sampleState')) this.store.setState(this.sampleState ?? {});
        if (opening || changed.has('initialDocument')) this.store.setDocument(this.initialDocument);
        this._syncHostPage();
        this._status = 'ready';
    }

    override updated(changed: PropertyValues<this>) {
        if (!this.isConnected || this.editing || !this.client) return;
        if (changed.has('initialDocument') && this.initialDocument !== null && this._status === 'ready') {
            this.store.setDocument(this.initialDocument);
        }
        if (changed.has('pageId')) this._syncHostPage();
        const target = this.client.target;
        const hostContextId = typeof this.contextId === 'string' ? this.contextId.trim() : '';
        const drift = (changed.has('userId') && changed.get('userId') !== undefined)
            || (changed.has('companyId') && changed.get('companyId') !== undefined)
            || (changed.has('flowId') && this.flowId !== target.flowId)
            || (changed.has('embedId') && this.embedId !== target.embedId)
            || (changed.has('branchId') && normalizeFlowUIBranchId(this.branchId) !== target.branchId)
            || (changed.has('contextId') && hostContextId !== '' && hostContextId !== this.client.contextId);
        if (drift) void this._restart();
    }

    private _emit(name: string, detail: FlowUiRecord = {}) {
        this.dispatchEvent(new CustomEvent(name, { bubbles: true, composed: true, detail }));
    }

    _embedPageUrl() {
        const embedId = typeof this.embedId === 'string' ? this.embedId.trim() : '';
        if (embedId === '') return '';
        return `${window.location.origin}/flow-embed-page?embed=${encodeURIComponent(embedId)}`;
    }

    _dispose() {
        this._hitl?.dispose();
        this._hitl = null;
        void stopFlowUIVoiceSession(this);
        this.client?.dispose();
        this.client = null;
        this.modelOptions = [];
        this.llmSelection = null;
        this._status = 'idle';
    }

    async _restart() {
        const generation = ++this._generation;
        this._unsubscribeStore();
        this._dispose();
        if (generation !== this._generation || !this.isConnected) return;
        // Поздние кадры и завершение загрузок предыдущего диалога остаются в его store.
        const offline = this.store.offline;
        this.store = new FlowUIStore();
        this.store.setOffline(offline);
        this._unsubscribeStore = this.store.subscribe(() => this._onStoreChange());
        await this._start();
    }

    /** Вкладка страницы редактора — после setDocument store ещё может держать start_page_id. */
    _syncHostPage() {
        if (this.pageId === '' || this.store.document === null) return;
        if (this.store.pageId === this.pageId || !this.store.page(this.pageId)) return;
        this.store.navigate(this.pageId);
    }

    async _start() {
        await this.updateComplete;
        if (!this.isConnected || this.editing || this.client) return;
        const generation = this._generation;
        try {
            const connection = {
                baseUrl: this.baseUrl,
                credentials: this.credentials === 'omit' ? 'omit' as const : 'include' as const,
                getHeaders: async () => {
                    const headers = new Headers(await this.getRequestHeaders?.());
                    headers.set('Accept-Language', this.resolvedLocale);
                    return Object.fromEntries(headers);
                },
            };
            if (this.profile === 'operator_handoff') {
                this._hitl = new FlowUIHitlTransport(this.workItemId, this.interactionPolicy, connection);
                const { conversation } = this._hitl;
                this.flowId = conversation.flow_id;
                this.contextId = conversation.context_id;
                if (conversation.branch_id?.trim()) this.branchId = conversation.branch_id;
            }
            const client = new FlowUIClient({
                ...connection,
                flowId: this.flowId,
                embedId: this.embedId,
                branchId: this.branchId,
                deliveryProfile: this.sessionNavigation && !this.readonly && this.flowId
                    ? chatProfileKey(this.baseUrl, this.companyId, this.userId, this.flowId, normalizeFlowUIBranchId(this.branchId)) : '',
                getVariables: () => (typeof this.getExtraMetadataVariables === 'function' ? this.getExtraMetadataVariables() : null),
                getBreakpoints: () => (typeof this.getBreakpoints === 'function' ? this.getBreakpoints() : null),
                clientTools: this.clientToolsHandler,
                getLlmSelection: () => {
                    if (this.llmSelection === 'invalid') throw new Error('model_incomplete');
                    return this.llmSelection;
                },
                store: this.store,
            });
            client.on('frame', (frame) => this._emit('flow-ui-a2a-frame', { contextId: client.contextId, frame }));
            client.on('error', (error) => this._emit('flow-ui-error', { error: error instanceof Error ? error : new Error(String(error)) }));
            this.client = client;
            this._status = 'loading';
            this._emit('flow-ui-opening');
            if (this._hitl) {
                await this._hitl.attach(client);
            } else {
                const trimmedContextId = this.contextId.trim();
                await client.open({
                    contextId: trimmedContextId.length === 0 ? null : trimmedContextId,
                    document: this.initialDocument,
                    onCatalog: this.modelPicker ? this._setCatalog : undefined,
                });
            }
            if (generation !== this._generation || this.client !== client) return;
            this.contextId = client.contextId === null ? '' : client.contextId;
            this._syncHostPage();
            this._status = 'ready';
            this._emit('flow-ui-ready', { contextId: client.contextId });
            this._emit('flow-ui-identity-changed', { image_url: hostIdentityImageSrc(this) });
        } catch (error) {
            if (generation !== this._generation) return;
            if (flowUIIsAbortError(error)) return;
            if (typeof error === 'object' && error !== null && 'status' in error && error.status === 404) {
                // Отсутствие ветки ассистента не ломает закрытый drawer.
                this._status = 'unavailable';
                this._emit('flow-ui-unavailable', { error });
                return;
            }
            this._error = error;
            this._status = 'error';
            this._emit('flow-ui-error', { error, operation: 'open' });
        }
    }

    private readonly _setCatalog = (result: { options: ChatModelOption[] } | { error: unknown }) => {
        if ('error' in result) this._emit('flow-ui-error', { error: result.error, operation: 'model-catalog' });
        if (this._status === 'loading' && this._modelKey) this.llmSelection = storedLlmSelection(this._modelKey);
        this.modelOptions = 'error' in result ? [] : result.options;
        this.store.emitChange();
    };

    async refreshChatModels() {
        if (this.modelPicker) await this.client?.syncChatCatalog(this._setCatalog);
    }

    private get _modelKey(): string {
        if (!this.client?.canSelectChatModel || !this.client.contextId || !this.flowId) return '';
        return chatProfileKey(this.baseUrl, this.companyId, this.userId, this.flowId,
            this.client.target.branchId, this.client.contextId);
    }

    /** `null` — автоматический выбор для каждого шага. */
    selectLlm(selection: LLMSelection | null) {
        if (!this.modelPicker || !this.client?.canSelectChatModel) return;
        const option = selectedModelOption(this.modelOptions, selection);
        if (selection && (!option || option.unavailableReason)) return;
        this.llmSelection = selection;
        persistLlmSelection(this._modelKey, selection);
        this.store.emitChange();
    }

    _onStoreChange() {
        if (this.client?.contextId && this.contextId !== this.client.contextId) {
            this.contextId = this.client.contextId;
            this.llmSelection = this.modelPicker ? storedLlmSelection(this._modelKey) : null;
        }
        this.requestUpdate();
        if (this._status === 'ready') this._emit('flow-ui-state-changed', { state: this.store.state, pageId: this.store.pageId });
    }

    get resolvedLocale(): string {
        return resolveFlowUILocale(this.locale);
    }

    get interface(): FlowUiRecord | null { return this.store.interface; }

    get capabilities(): FlowUiRecord {
        if (this.editing) return EDITING_CAPABILITIES;
        const capabilities = flowRecord(this.interface?.capabilities);
        if (!capabilities) throw new Error('platform-flow-ui: capabilities require interface');
        return capabilities;
    }

    get hitlMode(): HitlMode | null {
        if (this.profile !== 'operator_handoff') return null;
        const mode = this.interactionPolicy?.mode;
        if (mode !== 'single_reply' && mode !== 'takeover') throw new Error(`platform-flow-ui: operator_handoff requires HITL mode, got ${JSON.stringify(mode)}`);
        return mode;
    }

    /** Ожидание оператора на стороне пользователя (interrupt operator_task в активном Task). */
    get userHandoff() {
        if (this.profile === 'operator_handoff') return null;
        return operatorHandoffFromTasks(this.store.tasks.tasksById, this.store.tasks.taskOrder);
    }

    private get viewer() { return flowRecord(this.interface?.viewer); }

    private get interactiveMember() {
        return !this.editing && !this.embedId && this.companyId && this.viewer?.auth_mode === 'platform' && this.viewer.can_interact === true;
    }

    get voicePrice() {
        if (!this.renderVoicePrice || !this.interactiveMember || this.effectiveReadonly || this.hitlMode !== null
            || this.capabilities.voice !== true || !this.voiceSessionReady()) return nothing;
        return this.renderVoicePrice(this.companyId, flowRecord(this.interface?.voice_providers) ?? null);
    }

    get personalWorkspace() {
        if (!this.interactiveMember || this.profile !== 'spa' || this.readonly || !this.client || !this.userId) return null;
        return { catalog: this.client.createdTasks, companyId: this.companyId, userId: this.userId };
    }

    get effectiveReadonly() {
        if (this.readonly || this.editing) return true;
        if (this.profile === 'operator_handoff') return this.interactionPolicy?.can_send !== true || this._hitl?.completed === true;
        return this.viewer?.can_interact === false || this.userHandoff?.mode === 'single_reply';
    }

    /** Контекст рендера блоков страницы и карточек ленты. */
    blockContext(): FlowUiRenderContext {
        return buildFlowUiBlockContext(this);
    }

    setFieldValue(field: string, value: unknown) {
        this.store.setEdit(field, value);
    }

    /**
     * ui-action: значения полей страницы + payload действия одним data Part.
     * У оператора (``operator_handoff``) ход уходит текстом HITL-транспорта: у него нет A2A-хода.
     */
    async submitAction(block: FlowUiBlock, action: FlowUiRecord) {
        if (this.effectiveReadonly || this.store.turnActive || this.store.streaming || (this._hitl && this.store.offline)) return;
        const { fields, missing } = this.store.collectFields();
        this.store.setFieldErrors(missing);
        if (missing.size > 0) return;
        if (this._hitl) {
            await this._hitl.send(operatorTurnFromAction(action, fields, this.store.inputBlocks(), this.resolvedLocale as 'ru' | 'en'));
            this.store.clearEdits(Object.keys(fields));
            return;
        }
        await this._submit({ action: { action: action.name, source: block.block_id, fields, payload: recordField(action.payload, 'flow-ui action payload') } });
    }

    async sendText(text: string, files: File[] | FlowUiRecord[], onFilesReady?: () => void) {
        if (this.effectiveReadonly) return;
        if (this._hitl) {
            await this._hitl.send({ text, files }, onFilesReady);
            return;
        }
        if (!files.length) return this._submit({ text });
        const refs = await this._uploadFiles(files, '');
        if (!refs) return;
        const sources = fileSources(refs);
        onFilesReady?.();
        await this._submit({ text, files: sources });
    }

    private async _submit(message: FlowUiSendInput) {
        const client = this.client;
        if (!client) throw new Error('platform-flow-ui: client is not ready');
        if (selectedModelOption(this.modelOptions, this.llmSelection)?.unavailableReason) throw new Error('model_unavailable');
        const contextId = client.contextId;
        this._emit('flow-ui-submit-start', { contextId });
        let task = null;
        try {
            task = await client.send(message);
        } finally {
            if (this.client === client && client.contextId === contextId) {
                this._emit('flow-ui-submit-end', { contextId, taskId: task ? task.id : null });
            }
        }
    }

    private async _uploadFiles(files: unknown, field: string) {
        if (this.capabilities.files !== true) throw new Error('flow-ui: file upload is disabled for this interface');
        const flowId = this.interface?.flow_id;
        if (typeof flowId !== 'string' || flowId === '') throw new Error('flow-ui: interface flow_id is required for file upload');
        const { client, contextId, store } = this;
        const current = () => this.client === client && this.contextId === contextId && this.store === store;
        const refs = await uploadSessionFiles(files, {
            baseUrl: this.baseUrl,
            credentials: this.credentials === 'omit' ? 'omit' : 'include',
            flowId,
            contextId: client?.contextId ?? contextId,
            getHeaders: typeof this.getRequestHeaders === 'function' ? this.getRequestHeaders : undefined,
            onProgress: record => { if (current()) this._emit('flow-ui-file-progress', { ...record, field }); },
        });
        return current() ? refs : null;
    }

    async uploadFieldFiles(block: FlowUiBlock, files: unknown) {
        const field = presentText(block.field);
        const { store, contextId } = this;
        store.setUploading(field, true);
        try {
            const refs = await this._uploadFiles(files, field);
            if (!refs) return;
            const current = store.fieldValue(field);
            const merged = block.multiple === true ? [...(Array.isArray(current) ? current : []), ...refs] : refs.slice(0, 1);
            this.setFieldValue(field, merged);
            this._emit('flow-ui-files-ready', { field, files: merged });
        } finally {
            if (store !== this.store || contextId === this.contextId) store.setUploading(field, false);
        }
    }

    navigate(pageId: string) {
        this.store.navigate(pageId);
        this._emit('flow-ui-navigation', { pageId });
    }

    async startNewContext(reservedId?: string) {
        if (!this.client) throw new Error('platform-flow-ui: client is not ready');
        stopStreamTtsPlayback();
        const contextId = this.client.resetContext(reservedId);
        this.contextId = contextId === null ? '' : contextId;
        this._emit('flow-ui-ready', { contextId });
        return contextId;
    }

    cancelActiveTask() {
        stopStreamTtsPlayback();
        return this.client?.cancel();
    }

    requestTaskCancellation() {
        const { store } = this;
        const taskId = store.activeTaskId;
        void this.cancelActiveTask()?.catch(error => store.showCancellationFailure(taskId, error));
    }

    applyA2AFrame(frame: unknown) {
        if (!this.client) return undefined;
        const record = flowRecord(frame);
        if (record === undefined) throw new Error('platform-flow-ui: A2A frame required');
        return this.client.applyFrame(record);
    }

    createShare(options?: { permission?: string; redactedPaths?: string[]; expiresInSeconds?: number }) {
        if (!this.client) throw new Error('platform-flow-ui: client is not ready');
        return this.client.createShare(options);
    }

    revokeShare(grantId: unknown) {
        if (!this.client) throw new Error('platform-flow-ui: client is not ready');
        return this.client.revokeShare(grantId);
    }

    stopVoice() {
        void stopFlowUIVoiceSession(this);
        this._emit('flow-ui-stop-voice');
    }

    voiceSessionReady() {
        return flowUIVoiceSessionReady(this);
    }

    toggleVoiceSession() {
        return toggleFlowUIVoiceSession(this);
    }

    openBrowserPreview(options: { url?: unknown; title?: unknown; status?: unknown }) {
        openFlowUIBrowserPreview(this, options);
    }

    get sessionNavigation(): boolean {
        return this.profile === 'spa' && this.display === 'page' && !this.embedId && !this.initialDocument;
    }

    get conversationPage(): boolean {
        if (!this.store.document) return false;
        const page = this.store.page(this.store.pageId);
        return page !== null && pageFillsViewport(page);
    }

    _chromeMode() {
        if (this.editing || this.initialDocument !== null || this.profile === 'editor_test' || this.profile === 'operator_handoff') return 'none';
        if (this.store.navigationPages.length > 1) return 'full';
        if (this.display === 'drawer') return 'minimal';
        if (this.profile !== 'spa' && this.display !== 'panel') return 'full';
        // Personal tools use the current session's rights independently of link sharing.
        if (this.sessionNavigation && this.viewer?.auth_mode === 'platform' && this.viewer.can_interact === true) return 'minimal';
        return this.viewer?.can_share === true ? 'minimal' : 'none';
    }

    get assistantName(): string {
        return resolveAssistantName(this.assistantTitle, this.interface);
    }

    private _brandTitle(page: FlowUiPage) {
        return this.assistantName || resolvedText(page.title, this.store.state) || getPlatformBrandBootstrap()?.platformName || 'AI';
    }

    /** Ссылка на пространство NETWORKLE доступна внутри платформы. Desktop передаёт platform-ui-origin. */
    private _memoryNetworkleHref(): ((namespace: string) => string) | null {
        if (this.profile !== 'spa') return null;
        return (namespace) => platformAbsoluteUrl(`/networkle/namespaces/${encodeURIComponent(namespace)}`, this.platformUiOrigin);
    }

    private _topActions(chromeMode: string, locale: string, showStop: boolean, settings: FlowUIConversationSettings) {
        const files = settings.show_files_panel === false || this.capabilities.files === false ? [] : sessionFiles(this.store);
        const viewer = this.viewer;
        const share = keyed(this.client, html`<flow-ui-share-menu .host=${this} .contextId=${this.contextId} locale=${locale}
            ?can-share=${viewer?.can_share === true} embed-page-url=${this._embedPageUrl()}></flow-ui-share-menu>`);
        const memoryBanks = settings.show_memory === false || settings.show_activity === false ? [] : memoryBanksOfInterface(this.interface);
        const memoryEvents = memoryBanks.length ? memoryActivityOfTasks(this.store.orderedTasks()) : [];
        const working = this.store.taskWorking;
        return html`<div class="top-actions">
            ${this.sessionNavigation && viewer?.auth_mode === 'platform' && this.client
                ? html`<flow-ui-skills .client=${this.client} locale=${locale}></flow-ui-skills>` : nothing}
            ${memoryBanks.length > 0 ? html`<flow-ui-memory-brains .banks=${memoryBanks} .events=${memoryEvents} locale=${locale} .networkleHref=${this._memoryNetworkleHref()}></flow-ui-memory-brains>` : nothing}
            ${files.length > 0 ? html`<flow-ui-files-panel .currentId=${this.store.currentDocument?.currentId} .platformUiOrigin=${this.platformUiOrigin} .files=${files} locale=${locale}></flow-ui-files-panel>` : nothing}
            ${this.effectiveReadonly && chromeMode === 'full' ? html`<span class="readonly-pill">${flowUIText(locale, 'read_only')}</span>` : nothing}
            <flow-ui-task-controls .active=${showStop} .waiting=${!working}
                .cancelling=${this.store.cancelling} .canCancel=${settings.allow_cancel !== false && this.capabilities.cancel === true && !this.effectiveReadonly}
                locale=${locale} @task-cancel=${() => this.requestTaskCancellation()}></flow-ui-task-controls>
            ${this.display === 'drawer' ? this._drawerControls(locale, share, true) : share}
        </div>`;
    }

    /** Expand/close drawer обрамляют содержимое (share-меню); с упавшим интерфейсом остаётся только close. */
    private _drawerControls(locale: string, content: unknown, showExpand: boolean) {
        return html`<flow-ui-drawer-controls .expanded=${this.drawerExpanded} ?show-expand=${showExpand} locale=${locale} platform-ui-origin=${this.platformUiOrigin}
            @drawer-expand-toggle=${() => this._emit('flow-ui-drawer-expand-toggle', { expanded: !this.drawerExpanded })} @drawer-close=${() => this._emit('flow-ui-drawer-close')}>${content}</flow-ui-drawer-controls>`;
    }

    /** Композер оператора, когда у интерфейса нет блока conversation. */
    private _hostComposer(page: FlowUiPage | null) {
        if (this.profile !== 'operator_handoff' || this.effectiveReadonly || (page !== null && pageFillsViewport(page))) return nothing;
        return html`<flow-ui-conversation composer-only .host=${this}></flow-ui-conversation>`;
    }

    override render() {
        const locale = this.resolvedLocale;
        this.setAttribute('data-resolved-theme', resolveFlowUITheme(this.theme, globalThis.document));
        if (this._status === 'unavailable') {
            return nothing;
        }
        if (this._status !== 'ready' || !this.store.document) {
            const content = this._status === 'error'
                ? html`<flow-ui-error-boundary .error=${this._error} locale=${locale}></flow-ui-error-boundary>`
                : html`<div class="skeleton motion-skeleton-group" aria-busy="true" aria-label=${flowUIText(locale, 'loading_interface')}><div class="motion-skeleton"></div><div class="motion-skeleton"></div><div class="motion-skeleton"></div></div>`;
            if (this.display !== 'drawer') return content;
            this.setAttribute('data-chrome', 'minimal');
            return html`<div class="shell"><header class="topbar"><div class="top-actions">${this._drawerControls(locale, nothing, false)}</div></header><main class="viewport">${content}</main></div>`;
        }
        const page = this.store.page(this.store.pageId);
        if (page === null) {
            throw new Error('platform-flow-ui: current page is missing');
        }
        const chromeMode = this._chromeMode();
        const fitDocument = this.editing || this.initialDocument !== null;
        const tabs = this.store.navigationPages;
        this.setAttribute('data-chrome', chromeMode);
        this.setAttribute('data-fit', fitDocument ? 'document' : 'viewport');
        const inComposer = this.conversationPage && this.store.taskWorking && !this.effectiveReadonly && this.hitlMode === null;
        const showStop = this.store.taskCancellable && !inComposer;
        const settings = this.store.conversationSettings();
        const showBrand = chromeMode === 'full' && !this.sessionNavigation;
        const title = showBrand ? this._brandTitle(page)
            : this.display === 'drawer' && chromeMode === 'minimal' && !this.store.conversationEmpty ? this.assistantName : '';
        const toasts = this.editing || pageFillsViewport(page) ? [] : deriveTurnToasts(this.store, settings, locale, { allowCancel: this.capabilities.cancel === true && !this.effectiveReadonly });
        const offline = this.initialDocument === null && this.store.offline;
        const status = this.initialDocument !== null ? 'status_preview'
            : offline ? 'status_offline'
            : this.effectiveReadonly ? 'status_read_only'
            : this.store.error ? 'status_error' : 'status_live';
        return html`<div class="shell" data-chrome=${chromeMode}>
            ${chromeMode !== 'none' ? html`<header class="topbar" part=${chromeMode === 'minimal' && !showStop ? 'tools' : nothing}>
                ${title ? html`<div class="brand">
                    ${showBrand ? html`<span class="mark" aria-hidden="true"><img src=${hostIdentityImageSrc(this)} alt=""></span>` : nothing}
                    <span class="brand-label" title=${title}>${title}</span>
                </div>` : nothing}
                ${chromeMode === 'full' && tabs.length > 1 ? html`<nav aria-label=${flowUIText(locale, 'pages_nav')}>
                    ${tabs.map((item: FlowUiPage) => html`<button type="button" class="page" aria-current=${item.page_id === page.page_id ? 'page' : nothing} @click=${() => this.navigate(item.page_id)}>${resolvedText(item.title, this.store.state) || item.page_id}</button>`)}
                </nav>` : nothing}
                ${this._topActions(chromeMode, locale, showStop, settings)}
            </header>` : nothing}
            <main class="viewport">
                ${renderWaitingBanner(locale, this.client?.clientToolsWaiting ?? null, this.userHandoff, this.store)}
                <flow-ui-page .host=${this} .page=${page} .selectedBlockId=${this.editing ? this.selectedBlockId : ''} ?editing=${this.editing} ?fluid=${fitDocument} ?show-title=${chromeMode !== 'full' && !pageFillsViewport(page)}></flow-ui-page>
                ${this._hostComposer(page)}
            </main>
            ${chromeMode === 'full' ? html`<footer class="statusbar"><span class="status" role="status"><span class="dot ${offline ? 'pending' : this.store.error ? 'error' : ''}"></span>${flowUIText(locale, status)}</span></footer>` : nothing}
            ${toasts.length > 0 ? html`<flow-ui-turn-toasts .toasts=${toasts} locale=${locale} @turn-toast-cancel=${() => this.requestTaskCancellation()}></flow-ui-turn-toasts>` : nothing}
        </div>`;
    }
}
if (!customElements.get('platform-flow-ui')) customElements.define('platform-flow-ui', PlatformFlowUI);
