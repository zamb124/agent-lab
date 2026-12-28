/**
 * Блок ``conversation``: лента ходов (Task → ход) и композер. Читает store хоста и подписывается
 * на него; отправка, отмена, загрузка файлов и голос — методы хоста ``<platform-flow-ui>``.
 */

import { repeat } from 'lit/directives/repeat.js';
import { unsafeHTML } from 'lit/directives/unsafe-html.js';
import { LitElement, html, nothing, type PropertyValues } from 'lit';
import { formatFileSize } from '../../utils/format-file-size.js';
import { composerFieldStyles, installComposerSizing } from '../../components/composer-field.js';
import { renderFileInput } from '../../components/file-input.js';
import { blockStyles, renderBlocks } from '../blocks/registry.js';
import { memorySources } from '../blocks/memory.js';
import { activityChips } from '../blocks/platform.js';
import { openSessionFile } from '../../utils/open-platform-file.js';
import { presentText } from './platform-flow-ui-helpers.js';
import type { A2aFileSource } from '../../a2a/a2a-codec.js';
import { A2aRejection } from '../../a2a/a2a-stream.js';
import type { LLMSelection } from '../../a2a/contract.gen.js';
import { parseLlmSelection } from '../../components/llm/llm-selection.js';
import { selectedModelOption } from '../../components/llm/model-registry.js';
import type { PlatformFlowUI } from './platform-flow-ui.js';
import type { ConversationDraft, ConversationTurn, ConversationTurnDialogueItem, FlowUiSettings } from '../runtime/conversation.js';
import { conversationTurns, reasoningActivity } from '../runtime/conversation.js';
import { hostIdentityImageSrc } from '../runtime/agent-identity-image.js';
import { isPlainRecord } from '../../events/payload.js';
import { resolvedText } from '../runtime/templating.js';
import { flowUIGlyph } from '../utils/glyph.js';
import { markdownToHtml } from '../../utils/markdown.js';
import { catalogChoice, flowUIText, hitlComposerSendLabel } from '../utils/text.js';
import { conversationStyles } from './flow-ui-conversation.styles.js';
import './flow-ui-model-picker.js';
import './flow-ui-task-controls.js';

const FIRST_COMPOSER = 'linnex.composer';

function modelPickerSelection(event: Event): LLMSelection | null {
    if (!(event instanceof CustomEvent) || !isPlainRecord(event.detail)) {
        throw new Error('flow-ui conversation: model-select detail must be an object');
    }
    const selection = parseLlmSelection(event.detail.selection);
    if (!selection && event.detail.selection !== null) throw new Error('flow-ui conversation: invalid model selection');
    return selection;
}

export interface ConversationDrafts {
    get(context: string): ConversationDraft | undefined;
    set(context: string, draft: ConversationDraft): void;
    delete(context: string): void;
}

export type FlowUiConversationHost = Pick<PlatformFlowUI,
    'store' | 'interface' | 'platformUiOrigin' | 'conversationDrafts' | 'resolvedLocale' | 'assistantName' | 'sessionNavigation'
    | 'contextId' | 'editing' | 'effectiveReadonly' | 'capabilities' | 'hitlMode' | 'userHandoff' | 'voiceSessionActive'
    | 'voiceSessionReady' | 'toggleVoiceSession' | 'modelPicker' | 'client' | 'modelOptions' | 'llmSelection'
    | 'refreshChatModels' | 'selectLlm' | 'requestTaskCancellation' | 'sendText' | 'blockContext' | 'dispatchEvent'>;

interface ActionButtonExtra {
    kind?: string;
    copied?: boolean;
}

export class FlowUIConversation extends LitElement {
    declare host: FlowUiConversationHost | null;
    declare settings: FlowUiSettings;
    declare blockId: string;
    declare editing: boolean;
    declare _text: string;
    declare _sending: boolean;
    declare _sendFailed: boolean;
    declare _files: File[];
    declare _missingFiles: number;
    declare _copiedTaskId: string;
    declare _dropActive: boolean;
    private _unsubscribe: (() => void) | null = null;
    private _stickToBottom = true;
    private _lastBottom = 0;
    private _renderedContext: string | null | undefined;
    private _observedFeed: HTMLElement | null = null;
    private readonly _feedSize = new ResizeObserver(() => this._followMessages());
    private _firstInput: { field: HTMLTextAreaElement; observer: IntersectionObserver } | null = null;
    private _inputMeasured = false;

    /** One anonymous timestamp per document, independent of native inspector attachment. */
    private _observeFirstInput() {
        if (this._inputMeasured || !this.isConnected) return;
        const field = this._draftContext && !this.host?.editing
            ? this.renderRoot.querySelector<HTMLTextAreaElement>('textarea[data-canon="composer"]:read-write') : null;
        if (this._firstInput?.field === field) return;
        this._firstInput?.observer.disconnect();
        this._firstInput = null;
        if (!field) return;
        if (performance.getEntriesByName(FIRST_COMPOSER, 'mark').length) {
            this._inputMeasured = true;
            return;
        }
        const observer = new IntersectionObserver(entries => {
            if (this._firstInput?.field !== field || !entries.some(entry => entry.intersectionRatio > 0)) return;
            if (!field.isConnected || !field.matches(':read-write')
                || !field.checkVisibility({ visibilityProperty: true, opacityProperty: true })) return;
            if (!performance.getEntriesByName(FIRST_COMPOSER, 'mark').length) performance.mark(FIRST_COMPOSER);
            this._inputMeasured = true;
            observer.disconnect();
            this._firstInput = null;
        });
        this._firstInput = { field, observer };
        observer.observe(field);
    }

    private _followMessages() {
        const feed = this._observedFeed;
        if (!feed || this.hasAttribute('data-empty') || !this._stickToBottom) return;
        this._lastBottom = Math.max(0, feed.scrollHeight - feed.clientHeight);
        feed.scrollTop = this._lastBottom;
    }
    private _dragDepth = 0;
    private _drafts?: ConversationDrafts | undefined;
    private _draftContext: string | null = null;

    static override properties = {
        host: { attribute: false },
        settings: { attribute: false },
        blockId: { attribute: false },
        editing: { type: Boolean, reflect: true },
        _text: { state: true },
        _sending: { state: true },
        _sendFailed: { state: true },
        _files: { state: true },
        _missingFiles: { state: true },
        _copiedTaskId: { state: true },
        _dropActive: { state: true },
    };

    static override styles = [blockStyles, composerFieldStyles, conversationStyles];

    constructor() {
        super();
        installComposerSizing(this);
        this.host = null;
        this.settings = {};
        this.blockId = '';
        this.editing = false;
        this._text = '';
        this._sending = false;
        this._sendFailed = false;
        this._files = [];
        this._missingFiles = 0;
        this._copiedTaskId = '';
        this._dropActive = false;
    }

    override connectedCallback() {
        super.connectedCallback();
        this._subscribe();
        if (this.hasUpdated) this.requestUpdate();
    }

    override disconnectedCallback() {
        super.disconnectedCallback();
        this._firstInput?.observer.disconnect();
        this._firstInput = null;
        this._feedSize.disconnect();
        this._observedFeed = null;
        this._unsubscribe?.();
        this._unsubscribe = null;
        this._dragDepth = 0;
        this._dropActive = false;
    }

    protected override willUpdate(changed: PropertyValues<this>) {
        const contextId = this.host?.store.contextId;
        const context = contextId ? JSON.stringify([contextId, this.blockId]) : null;
        const drafts = this.host?.conversationDrafts;
        if (this._draftContext === context && this._drafts === drafts) {
            if (context && drafts && (changed.has('_text') || changed.has('_files') || changed.has('_missingFiles'))) {
                if (this._text || this._files.length || this._missingFiles) {
                    drafts.set(context, { text: this._text, files: this._files, missingFiles: this._missingFiles });
                } else if (!this._sending || !changed.has('_sending')) {
                    // Clearing the visible composer for a send is not a user deletion.
                    drafts.delete(context);
                }
            }
            return;
        }
        this._draftContext = context;
        this._drafts = drafts;
        const saved = context ? drafts?.get(context) : undefined;
        this._text = saved?.text ?? '';
        this._files = saved?.files ?? [];
        this._missingFiles = saved?.missingFiles ?? 0;
        this._sendFailed = false;
        this._stickToBottom = true;
    }

    override updated(changed: PropertyValues<this>) {
        if (changed.has('host')) this._subscribe();
        this._observeFirstInput();
        const feed = this.renderRoot.querySelector<HTMLElement>('.task-feed');
        if (this.isConnected && feed !== this._observedFeed) {
            this._feedSize.disconnect();
            this._observedFeed = feed;
            for (const element of [feed, feed?.querySelector('.turns')]) {
                if (element) this._feedSize.observe(element);
            }
        }
        const store = this.host?.store;
        if (feed && store?.revealTaskId) {
            const turn = feed.querySelector<HTMLElement>(`article[data-task-id="${CSS.escape(store.revealTaskId)}"]`);
            if (turn) {
                store.revealTaskId = null;
                this._stickToBottom = false;
                feed.scrollTop += turn.getBoundingClientRect().top - feed.getBoundingClientRect().top - 12;
                if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
                    turn.animate([{ background: 'var(--accent-subtle)' }, { background: 'transparent' }], 1600);
                }
            }
        }
        // Equal-height histories do not trigger ResizeObserver. Follow once on
        // the first populated render, after giving an explicit search hit priority.
        const context = this.hasAttribute('data-empty') ? undefined : this._draftContext;
        if (changed.has('host') || context !== this._renderedContext) {
            this._renderedContext = context;
            this._followMessages();
        }
    }

    private _subscribe() {
        this._unsubscribe?.();
        this._unsubscribe = this.host?.store.subscribe(() => this.requestUpdate()) ?? null;
    }

    private _onFeedScroll(event: Event) {
        const feed = event.currentTarget;
        if (!(feed instanceof HTMLElement)) throw new Error('flow-ui conversation: feed must be an element');
        // The reply can grow between a scroll and its event. Only count the distance
        // the reader moved from the previous bottom, not the height of the new text.
        const bottom = feed.scrollHeight - feed.clientHeight;
        const reference = this._stickToBottom ? Math.min(this._lastBottom, bottom) : bottom;
        this._stickToBottom = this.hasAttribute('data-empty') || reference - feed.scrollTop < 48;
    }

    private get _locale(): string {
        // resolvedLocale, а не сырой host.locale: атрибут 'auto' не является
        // локалью — flowUIText('auto', ...) молча падал бы в en
        return this.host?.resolvedLocale ?? 'ru';
    }

    private _label(template: unknown): string {
        if (!this.host || template === null || template === undefined) return '';
        return presentText(resolvedText(template, this.host.store.state));
    }

    private get _blockedModel() {
        const host = this.host;
        if (!host?.llmSelection || host.hitlMode !== null || host.editing) return undefined;
        return selectedModelOption(host.modelOptions, host.llmSelection)?.unavailableReason;
    }

    private get _canSend() {
        const host = this.host;
        return host && !host.editing && !host.effectiveReadonly && !host.store.offline && !this._sending && !this._blockedModel
            && !host.store.turnActive && !host.store.streaming && !this._missingFiles
            && (this._text.trim() !== '' || this._files.length > 0);
    }

    private async _send() {
        const host = this.host;
        if (!host || !this._canSend) return;
        if (this.ownerDocument.documentElement.hasAttribute('data-keyboard-visual')) {
            this.renderRoot.querySelector('textarea')?.blur();
        }
        const draft = this._text;
        const text = draft.trim();
        const files = this._files;
        const contextId = host.contextId;
        const key = this._draftContext;
        const drafts = this._drafts;
        // Files upload before the command exists. A killed process must still find
        // this draft until the upload succeeds, but never delete a newer selection.
        const onFilesReady = key && drafts && files.length ? () => {
            if (drafts.get(key)?.files === files) drafts.delete(key);
        } : undefined;
        if (key && !files.length) drafts?.delete(key);
        this._sending = true;
        this._sendFailed = false;
        this._text = '';
        this._files = [];
        this._stickToBottom = true;
        try {
            await host.sendText(text, files, onFilesReady);
        } catch (error) {
            if (!this.isConnected || this.host !== host || host.contextId !== contextId || this._drafts !== drafts) {
                if (key && drafts && !drafts.get(key)) drafts.set(key, { text: draft, files, missingFiles: 0 });
                return;
            }
            // A newer draft belongs to the user, even if the earlier request failed.
            if (this._text === '' && this._files.length === 0) {
                this._text = draft;
                this._files = files;
            }
            this._sendFailed = true;
            if (host.store.error !== error) host.store.setError(error);
        } finally {
            this._sending = false;
        }
    }

    private _onKeydown(event: KeyboardEvent) {
        if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return;
        event.preventDefault();
        void this._send();
    }

    private _onComposerInput(event: Event) {
        const target = event.currentTarget;
        if (!(target instanceof HTMLTextAreaElement)) throw new Error('flow-ui conversation: composer must be a textarea');
        if (this._sendFailed && this.host?.store.error instanceof A2aRejection) this.host.store.setError(null);
        this._sendFailed = false;
        this._text = target.value;
    }

    private _appendComposerFiles(files: File[]) {
        if (files.length === 0) return;
        this._missingFiles = Math.max(0, this._missingFiles - files.length);
        this._files = [...this._files, ...files];
    }

    private _onComposerDrag(event: DragEvent) {
        if (event.type === 'dragleave') {
            this._dragDepth = Math.max(0, this._dragDepth - 1);
            this._dropActive = this._dragDepth > 0;
            return;
        }
        if (!event.dataTransfer?.types.includes('Files')) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = 'copy';
        if (event.type === 'dragenter') {
            this._dragDepth++;
            this._dropActive = true;
        }
    }

    private _onFileTransfer(event: DragEvent | ClipboardEvent, filesAllowed: boolean) {
        const drop = event instanceof DragEvent;
        if (drop) {
            event.preventDefault();
            this._dragDepth = 0;
            this._dropActive = false;
        }
        if (!filesAllowed) return;
        const files = (drop ? event.dataTransfer : event.clipboardData)?.files;
        if (!files?.length) return;
        event.preventDefault();
        this._appendComposerFiles(Array.from(files));
    }

    private async _copy(turn: ConversationTurn) {
        await navigator.clipboard.writeText(turn.text);
        this._copiedTaskId = turn.taskId;
        setTimeout(() => { this._copiedTaskId = ''; }, 1500);
    }

    private _userFiles(files: A2aFileSource[]) {
        if (files.length === 0) return nothing;
        return html`<div class="files user">${files.map(file => {
            const name = presentText(file.original_name);
            const content = html`${flowUIGlyph('file-text', 15, this.host?.platformUiOrigin)}${name}`;
            return this.host?.sessionNavigation && typeof file.url === 'string' && file.url
                ? html`<button type="button" class="composer-file-chip" aria-label=${flowUIText(this._locale, 'open_file', { name })}
                    @click=${(event: Event) => event.currentTarget && openSessionFile(event.currentTarget, { ...file })}>${content}</button>`
                : html`<span class="composer-file-chip">${content}</span>`;
        })}</div>`;
    }

    private _interrupt(turn: ConversationTurn) {
        const interrupt = turn.interrupt;
        if (!interrupt) return nothing;
        if (interrupt.kind === 'user_message') {
            const question = interrupt.question.trim();
            const last = turn.entries.at(-1);
            return !question || question === turn.text.trim() || (last?.role === 'assistant' && last.text.trim() === question)
                ? nothing : this._reply(question, true);
        }
        if (interrupt.kind === 'breakpoint') {
            return html`<div class="interrupt-card">
                ${interrupt.question !== '' ? html`<div>${interrupt.question}</div>` : ''}
                <div class="breakpoint-actions">
                    <button type="button" class="fu-button" data-variant="primary"
                        @click=${() => { void this.host?.sendText('', []); }}>${flowUIText(this._locale, 'breakpoint_continue')}</button>
                </div>
            </div>`;
        }
        if (interrupt.kind === 'oauth_required') {
            return html`<div class="interrupt-card">
                ${interrupt.question !== '' ? html`<div>${interrupt.question}</div>` : ''}
                <a class="fu-button" data-variant="primary" href=${interrupt.authUrl} target="_blank" rel="noopener noreferrer">${flowUIText(this._locale, 'oauth_authorize')}</a>
            </div>`;
        }
        return interrupt.question !== '' ? html`<div class="interrupt-card">${interrupt.question}</div>` : nothing;
    }

    private _actionButton(className: string, label: string, glyph: string, onClick: () => void, extra: ActionButtonExtra = {}) {
        const origin = this.host === null ? '' : this.host.platformUiOrigin;
        return html`<button type="button" class="msg-action ${className}" title=${label} aria-label=${label}
            data-kind=${extra.kind ?? nothing} ?data-copied=${extra.copied === true} @click=${onClick}>
            ${flowUIGlyph(glyph, 18, origin)}
        </button>`;
    }

    private _observabilityButtons(turn: ConversationTurn) {
        const viewer = isPlainRecord(this.host?.interface) ? this.host?.interface?.viewer : null;
        const canEditFlow = isPlainRecord(viewer) && viewer.can_edit_flow === true;
        if (this.settings.show_trace_actions !== true && !canEditFlow) return nothing;
        const open = (kind: string) => this.host?.dispatchEvent(new CustomEvent('flow-ui-open-observability', {
            bubbles: true, composed: true, detail: { kind, taskId: turn.taskId, contextId: this.host === null ? null : this.host.contextId },
        }));
        return html`${this._actionButton('tracing-btn', flowUIText(this._locale, 'open_tracing'), 'git-branch', () => open('tracing'), { kind: 'tracing' })}
            ${this._actionButton('tracing-btn', flowUIText(this._locale, 'open_logs'), 'list', () => open('logs'), { kind: 'logs' })}`;
    }

    private _reply(text: string, question = false, turn?: ConversationTurn) {
        const author = turn?.author?.name;
        return html`<div class="bubble assistant ${question ? 'question' : ''}" data-task-id=${turn?.taskId ?? nothing}>
            ${typeof author === 'string' && author ? html`<div class="author">${author}</div>` : nothing}
            <div class="assistant-response fu-prose">${unsafeHTML(markdownToHtml(text))}</div>
        </div>`;
    }

    private _messageActions(turn: ConversationTurn) {
        if (!turn.settled || !turn.text) return nothing;
        return html`<div class="bubble-observability-actions">
            ${this._actionButton(
                'copy-btn',
                flowUIText(this._locale, this._copiedTaskId === turn.taskId ? 'message_copied' : 'message_copy'),
                this._copiedTaskId === turn.taskId ? 'check' : 'copy',
                () => this._copy(turn),
                { copied: this._copiedTaskId === turn.taskId },
            )}
            ${this._observabilityButtons(turn)}
        </div>`;
    }

    private _dialogue(turn: ConversationTurn) {
        return turn.dialogue.map((item: ConversationTurnDialogueItem) => item.role === 'user'
            ? html`<div class="bubble user">${item.text}</div>`
            : html`<div class="bubble operator">
                <div class="author">${flowUIText(this._locale, 'operator_label')}${typeof item.author?.name === 'string' && item.author.name.trim()
                    ? ` · ${item.author.name.trim()}` : nothing}</div>
                ${unsafeHTML(markdownToHtml(item.text))}
            </div>`);
    }

    private _turn(turn: ConversationTurn) {
        const host = this.host;
        const cards = turn.cards.length > 0 && host ? html`<div class="cards">${renderBlocks(turn.cards, { ...host.blockContext(), state: host.store.taskState(turn.taskId) })}</div>` : nothing;
        const live = !turn.settled && turn.interrupt === null;
        const reasoning = reasoningActivity(turn.reasoning, this._locale);
        const items = reasoning ? [...turn.activity, reasoning] : turn.activity;
        const firstReply = turn.entries.find(entry => entry.role === 'assistant');
        const agent = host?.sessionNavigation && !turn.author?.name && host.assistantName && (firstReply || turn.text || items.length || live)
            ? html`<div class="agent-byline"><img src=${hostIdentityImageSrc(host)} alt=""><span>${host.assistantName}</span></div>`
            : nothing;
        const writing = live && !!turn.text && !items.some(item => item.status === 'running');
        const phase = live && !writing ? flowUIText(this._locale, 'assistant_thinking') : '';
        return html`<article class="task" data-task-id=${turn.taskId} data-state=${turn.state}>
            ${repeat(turn.entries, entry => entry.id, entry => entry.role === 'user'
                ? html`${entry.text ? html`<div class="bubble user">${entry.text}</div>` : nothing}
                    ${entry.files ? this._userFiles(entry.files) : nothing}`
                : html`${entry === firstReply ? agent : nothing}
                    ${entry.activity ? activityChips(entry.activity, this._locale, host?.interface) : nothing}
                    ${this._reply(entry.text, entry.question)}`)}
            ${firstReply ? nothing : agent}
            ${activityChips(items, this._locale, host?.interface, phase)}
            ${turn.text ? this._reply(turn.text, false, turn) : nothing}
            ${writing ? activityChips([], this._locale, host?.interface, flowUIText(this._locale, 'assistant_typing')) : nothing}
            ${cards}
            ${host?.sessionNavigation && turn.state === 'TASK_STATE_COMPLETED' && (turn.text || turn.cards.length)
                ? memorySources(turn.activity, this._locale, host.platformUiOrigin) : nothing}
            ${this._messageActions(turn)}
            ${this._dialogue(turn)}
            ${this._interrupt(turn)}
            ${turn.error !== '' ? html`<div class="bubble error" role="alert">${turn.error}</div>` : ''}
            ${turn.state === 'TASK_STATE_CANCELED' ? html`<div class="author">${flowUIText(this._locale, 'task_canceled')}</div>` : ''}
        </article>`;
    }

    private _pending() {
        const pending = this.host === null ? null : this.host.store.pending;
        if (pending === null) return nothing;
        return html`<article class="task" data-pending="true">
            ${pending.text !== '' ? html`<div class="bubble user">${pending.text}</div>` : ''}
            ${this._userFiles(pending.files)}
            ${activityChips([], this._locale, this.host?.interface, flowUIText(this._locale, 'assistant_sending'))}
        </article>`;
    }

    private _usePrompt(text: string, immediate: boolean) {
        const field = this.renderRoot.querySelector('textarea');
        if (!field || field.readOnly || field.value || this._text || this._sending || this.editing) return;
        // A published shortcut may submit its own text, never a user's draft or attachments.
        if (immediate && !this._files.length) {
            this._text = text;
            void this._send();
            return;
        }
        field.value = text;
        field.dispatchEvent(new InputEvent('input', { bubbles: true }));
        field.focus({ preventScroll: true });
        field.setSelectionRange(text.length, text.length);
    }

    private _greeting() {
        const greeting = this._label(this.settings.greeting);
        const prompts = (Array.isArray(this.settings.suggested_prompts) ? this.settings.suggested_prompts : [])
            .map((item) => this._label(item))
            .filter((item) => item !== '');
        const title = presentText(this.host?.assistantName);
        const start = !this.editing && !this.host?.effectiveReadonly && greeting === '' && prompts.length === 0
            && this.host?.sessionNavigation === true;
        const attached = this._files.length > 0;
        const heading = this._missingFiles ? 'chat_draft_restored' : attached ? 'chat_files_start' : 'chat_start';
        const ideas: [string, string][] = attached
            ? [['summary', 'file-text'], ['dates', 'calendar'], this._files.length > 1 ? ['compare', 'layers'] : ['questions', 'search']]
            : [['letter', 'mail'], ['plan', 'list'], ['explain', 'search']];
        const canSuggest = !this._text && !this._missingFiles && !this._sending && !this.host?.store.turnActive && !this.host?.store.streaming
            && !this.host?.userHandoff && !this.host?.hitlMode;
        return html`<div class="greeting" ?data-start=${start} ?data-personal=${this.host?.sessionNavigation}>
            <img class="greeting-mark" src=${hostIdentityImageSrc(this.host)} alt="">
            ${start || title !== '' ? html`<h2 class="greeting-title">${start ? flowUIText(this._locale, heading) : title}</h2>` : nothing}
            ${greeting !== '' ? html`<p>${greeting}</p>` : nothing}
            ${canSuggest && (prompts.length || start) ? html`<div class="fu-prompts" role="group"
                aria-label=${flowUIText(this._locale, 'chat_ideas')}>
                ${prompts.length ? prompts.map(prompt => html`<button type="button" ?disabled=${this.host?.effectiveReadonly ?? true}
                    @click=${() => this._usePrompt(prompt, true)}>${prompt}</button>`)
                : ideas.map(([key, icon]) => html`<button type="button"
                    @click=${() => this._usePrompt(flowUIText(this._locale, 'idea_' + key + '_draft'), false)}>
                    ${flowUIGlyph(icon, 16, this.host?.platformUiOrigin)}${flowUIText(this._locale, 'idea_' + key)}
                </button>`)}
            </div>` : nothing}
        </div>`;
    }

    /** Модель следующего хода: пустой выбор — модель, которую задала компания. */
    private _modelPicker(host: FlowUiConversationHost, busy: boolean) {
        return html`<flow-ui-model-picker class="composer-model" locale=${this._locale}
            .platformUiOrigin=${host.platformUiOrigin} .options=${host.modelOptions} .selected=${host.llmSelection}
            @model-catalog-refresh=${() => host.refreshChatModels()}
            ?disabled=${busy} @model-select=${(event: Event) => host.selectLlm(modelPickerSelection(event))}></flow-ui-model-picker>`;
    }

    /** В редакторе композер показывается целиком, но инертен: WYSIWYG без отправки. */
    private _composer() {
        const host = this.host;
        if (!host) return nothing;
        const editing = host.editing === true;
        const showModels = !editing && host.hitlMode === null && host.modelPicker && host.client?.canSelectChatModel;
        const waitingOperator = !editing && host.userHandoff?.mode === 'single_reply';
        if (host.effectiveReadonly && !editing && !waitingOperator) return nothing;
        const locale = this._locale;
        const turnActive = !editing && host.store.turnActive;
        const streaming = !editing && host.store.streaming;
        const canStop = !editing && !host.effectiveReadonly && host.store.taskWorking && this.settings.allow_cancel !== false
            && host.capabilities.cancel === true && host.hitlMode === null;
        const sendLabel = hitlComposerSendLabel(locale, host.hitlMode) ?? flowUIText(locale, 'composer_send');
        const placeholderLabel = this._label(this.settings.placeholder);
        const placeholder = waitingOperator
            ? flowUIText(locale, 'hitl_input_after_reply')
            : placeholderLabel || flowUIText(locale, 'composer_placeholder');
        const filesAllowed = editing || (!waitingOperator && host.capabilities.files === true);
        const drag = filesAllowed ? this._onComposerDrag : nothing;
        const voiceAllowed = this.settings.allow_voice !== false
            && (editing || (host.capabilities.voice === true && host.hitlMode === null && host.voiceSessionReady()));
        const hasDraft = this._text.trim() !== '' || this._files.length > 0;
        const delivery = host.store.checkingDelivery;
        const unavailableReason = this._blockedModel;
        const remind = this._missingFiles > 0 && !waitingOperator && !editing;
        const voiceLabel = flowUIText(locale, host.voiceSessionActive ? 'voice_stop' : 'voice_start');
        return html`<div class="composer" data-editing=${editing ? 'true' : nothing}
            ?data-inline-actions=${!waitingOperator && !placeholderLabel && !showModels && host.hitlMode === null}
            ?data-drop-active=${filesAllowed && this._dropActive}
            @dragenter=${drag} @dragover=${drag} @dragleave=${drag}
            @drop=${(event: DragEvent) => this._onFileTransfer(event, filesAllowed)}>
            ${filesAllowed && this._dropActive
                ? html`<div class="composer-drop-hint" aria-hidden="true">${flowUIText(locale, 'file_upload_hint')}</div>`
                : nothing}
            ${this._files.length > 0 ? html`<div class="files">${this._files.map((file: File, index: number) => html`<span class="composer-file-chip">
                ${file.name} · ${formatFileSize(file.size)}
                <button type="button" aria-label=${flowUIText(locale, 'remove_file', { name: file.name })}
                    @click=${() => { this._files = this._files.filter((_: File, i: number) => i !== index); }}>${flowUIGlyph('close', 16, host.platformUiOrigin)}</button>
            </span>`)}</div>` : ''}
            ${unavailableReason ? html`<div class="attachment-note" role="status">
                <span>${unavailableReason === 'incomplete'
                    ? flowUIText(locale, 'model_incomplete')
                    : `${catalogChoice({ unavailableReason }, locale).disabledReason}. ${flowUIText(locale, 'model_choose_another')}`}</span>
            </div>` : nothing}
            ${this._sendFailed ? html`<div class="bubble error" role="alert">${flowUIText(locale,
                host.store.error instanceof A2aRejection ? 'composer_rejected' : 'composer_failed')}</div>` : nothing}
            ${remind ? html`<div class="attachment-note">
                <span id="missing-files" role="status">${flowUIText(locale, filesAllowed ? 'composer_reattach' : 'composer_no_upload',
                    { count: String(this._missingFiles) })}</span>
                <button type="button" @click=${() => {
                    this._missingFiles = 0;
                    this.renderRoot.querySelector('textarea')?.focus({ preventScroll: true });
                }}>${flowUIText(locale, 'composer_skip_missing')}</button>
            </div>` : nothing}
            ${delivery || (host.store.offline && hasDraft && !remind && !this._sending && !this._sendFailed && !waitingOperator && !editing)
                ? html`<div class="offline-note" role="status">${flowUIText(locale, delivery
                    ? host.store.offline ? 'composer_delivery_offline' : 'composer_check_delivery'
                    : host.hitlMode === 'single_reply' ? 'composer_offline_complete' : 'composer_offline')}</div>` : nothing}
            <textarea data-canon="composer" rows="1" .value=${this._text} placeholder=${placeholder} ?readonly=${waitingOperator}
                aria-describedby=${remind ? 'missing-files' : nothing}
                aria-label=${waitingOperator ? placeholder : flowUIText(locale, 'conversation_feed')}
                @input=${this._onComposerInput}
                @keydown=${this._onKeydown}
                @paste=${(event: ClipboardEvent) => this._onFileTransfer(event, filesAllowed)}></textarea>
            ${waitingOperator ? nothing : html`<div class="actions">
                ${filesAllowed ? html`<button type="button" class="icon-btn" title=${flowUIText(locale, 'attach_files')}
                    aria-label=${flowUIText(locale, 'attach_files')}
                    @click=${() => this.renderRoot.querySelector<HTMLInputElement>('input[type=file]')?.click()}>
                    ${flowUIGlyph('paperclip', 18, host.platformUiOrigin)}</button>
                    ${renderFileInput({ multiple: true, onChange: (event) => {
                        const input = event.currentTarget;
                        if (!(input instanceof HTMLInputElement) || !input.files) throw new Error('File selection required');
                        this._appendComposerFiles(Array.from(input.files));
                        input.value = '';
                    } })}
                ` : nothing}
                ${showModels ? this._modelPicker(host, turnActive || streaming) : ''}
                <span class="spacer"></span>
                ${voiceAllowed ? html`<button type="button" class="icon-btn composer-voice-session" aria-pressed=${host.voiceSessionActive ? 'true' : 'false'}
                    aria-label=${voiceLabel} title=${voiceLabel}
                    @click=${() => host.toggleVoiceSession()}>${flowUIGlyph(host.voiceSessionActive ? 'mic-off' : 'mic', 18, host.platformUiOrigin)}</button>` : ''}
                ${canStop
                    ? html`<flow-ui-task-controls composer active can-cancel locale=${locale} .cancelling=${host.store.cancelling}
                        @task-cancel=${() => host.requestTaskCancellation()}></flow-ui-task-controls>`
                    : html`<button type="button" class="icon-btn send" ?disabled=${!this._canSend} aria-label=${sendLabel} title=${sendLabel}
                        ?data-complete=${host.hitlMode === 'single_reply'} @click=${() => this._send()}>
                        ${host.hitlMode === 'single_reply' ? sendLabel : flowUIGlyph('arrow-up', 18, host.platformUiOrigin)}</button>`}
            </div>`}
        </div>`;
    }

    override render() {
        if (!this.host) return nothing;
        if (this.hasAttribute('composer-only')) return this._composer();
        const turns = conversationTurns(this.host.store, this.settings, this._locale);
        const empty = turns.length === 0 && this.host.store.pending === null;
        this.toggleAttribute('data-empty', empty);
        return html`<div class="task-feed" role="log" aria-label=${flowUIText(this._locale, 'conversation_feed')} @scroll=${this._onFeedScroll}>
            <div class="turns">
                ${empty ? this._greeting() : repeat(turns, turn => turn.taskId, turn => this._turn(turn))}
                ${this._pending()}
            </div>
        </div>
        ${this._composer()}`;
    }
}

if (!customElements.get('flow-ui-conversation')) customElements.define('flow-ui-conversation', FlowUIConversation);
