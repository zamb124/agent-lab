/** User-facing Flow UI host. Chat is only the default document template. */

import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import { css, html, nothing } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import '@platform/lib/components/platform-breadcrumbs.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import { leaveChatWorkspace } from '@platform/lib/components/flow-ui-workspace.js';
import type { ChatSession } from '@platform/lib/flow-ui/runtime/session-page.js';
import { PlatformFlowUI } from '@platform/lib/flow-ui/components/platform-flow-ui.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';

function presentText(value: unknown): string {
    if (value === undefined || value === null || value === false || value === 0 || value === '') return '';
    if (typeof value === 'number' && !Number.isFinite(value)) return '';
    return String(value);
}

function contextFromSession(flowId: string, sessionId: string) {
    const session = presentText(sessionId).trim();
    if (!session) return '';
    const prefix = `${flowId}:`;
    return session.startsWith(prefix) ? session.slice(prefix.length) : session;
}

export class ChatPage extends PlatformPage {
    static override properties: PropertyDeclarations = {
        flowId: { type: String, attribute: 'flow-id' },
        branchId: { type: String, attribute: 'branch-id' },
        sessionId: { type: String, attribute: 'session-id' },
        _contextId: { state: true },
        _conversation: { state: true },
        _compactToolbar: { state: true },
    }
    declare flowId: string;
    declare branchId: string;
    declare sessionId: string;
    declare _contextId: string;
    declare _conversation: boolean;
    declare _compactToolbar: boolean;

    static override styles: CSSResultGroup = [PlatformPage.styles, css`
        :host { flex: 1; min-width: 0; min-height: 0; height: 100%; display: flex; flex-direction: column; overflow: hidden; }
        .chat-topbar {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: var(--space-3);
            min-height: 48px;
            padding: var(--space-2) var(--island-page-inset);
        }
        .chat-topbar platform-breadcrumbs { min-width: 0; }
        .actions { display: flex; align-items: center; gap: var(--space-2); flex-shrink: 0; }
        platform-flow-ui { flex: 1 1 0; min-height: 0; }
        @media (max-width: 767px) {
            .chat-topbar { padding: var(--space-1) var(--island-page-inset); min-height: 40px; }
            .chat-topbar .actions {
                flex-shrink: 1;
                min-width: 0;
                gap: var(--space-1);
                overflow-x: auto;
                scrollbar-width: none;
            }
            .chat-topbar .actions::-webkit-scrollbar { display: none; }
        }
    `];
    private _flows: ControllerFor<'flows/flows'>;
    private _companyId: SelectController<string>;
    private _userId: SelectController<string>;
    private _resizeObserver: ResizeObserver | null = null;

    constructor() {
        super();
        this.flowId = '';
        this.branchId = 'base';
        this.sessionId = '';
        this._contextId = '';
        this._conversation = false;
        this._compactToolbar = false;
        this._flows = this.useResource('flows/flows');
        this._userId = this.select((state) => {
            const id = state.auth.user?.user_id;
            if (typeof id !== 'string' || !id.trim()) throw new Error('chat-page: user_id is required');
            return id;
        });
        this._companyId = this.select((state) => {
            const companyId = state.auth.activeCompanyId;
            if (typeof companyId !== 'string' || companyId.trim() === '') {
                throw new Error('chat-page: active company_id is required');
            }
            return companyId.trim();
        });
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this._resizeObserver = new ResizeObserver(([entry]) => {
            if (entry) this._compactToolbar = entry.contentRect.width < 540;
        });
        void this.updateComplete.then(() => {
            const toolbar = this.renderRoot.querySelector('.chat-topbar');
            if (toolbar) this._resizeObserver?.observe(toolbar);
        });
    }

    override disconnectedCallback(): void {
        this._resizeObserver?.disconnect();
        this._resizeObserver = null;
        super.disconnectedCallback();
    }

    override willUpdate(changed: PropertyValues<this>): void {
        if (changed.has('flowId') || changed.has('sessionId')) {
            this._contextId = contextFromSession(this.flowId, this.sessionId);
        }
    }

    override updated(changed: PropertyValues<this>): void {
        if (changed.has('flowId')) {
            return;
        }
        // A session belongs to the branch it was created with, so switching branch
        // cannot continue it — open a fresh screen on the selected branch.
        if (changed.has('branchId') && typeof changed.get('branchId') === 'string') {
            if (this.sessionId) return;
            void this._resetContext();
            return;
        }
        // Sidebar "open chat" navigates to flow_chat (no session). Same flow keeps the
        // platform-flow-ui instance, so we must explicitly start a new context.
        if (!changed.has('sessionId')) {
            return;
        }
        const previousSessionId = changed.get('sessionId');
        const hadSession = typeof previousSessionId === 'string' && previousSessionId.trim() !== '';
        const sessionCleared = !this.sessionId || String(this.sessionId).trim() === '';
        if (!hadSession || !sessionCleared) {
            return;
        }
        void this._resetContext();
    }

    _renderer(): PlatformFlowUI | null {
        const renderer = this.renderRoot.querySelector('platform-flow-ui');
        if (renderer === null) return null;
        if (!(renderer instanceof PlatformFlowUI)) {
            throw new Error('chat-page: platform-flow-ui is required');
        }
        return renderer;
    }
    _flow() {
        const found = this._flows.items.find((flow) => flow && flow.flow_id === this.flowId);
        return found === undefined ? null : found;
    }
    _branch() { return this.branchId && this.branchId !== 'base' ? this.branchId : 'default'; }
    _flowDisplayName() {
        const flow = this._flow();
        if (flow && typeof flow.name === 'string' && flow.name.trim().length > 0) {
            return flow.name.trim();
        }
        if (typeof this.flowId === 'string' && this.flowId.trim().length > 0) {
            return this.flowId.trim();
        }
        return this.t('routes.flow_chat');
    }
    _branchDisplayLabel() {
        if (!this.branchId || this.branchId === 'base') {
            return '';
        }
        const flow = this._flow();
        const branch = flow && flow.branches && typeof flow.branches === 'object'
            ? flow.branches[this.branchId]
            : null;
        if (branch && typeof branch.name === 'string' && branch.name.trim().length > 0) {
            return branch.name.trim();
        }
        return this.branchId;
    }
    _breadcrumbCurrentLabel() {
        const branchLabel = this._branchDisplayLabel();
        if (branchLabel.length > 0) {
            return this.t('chat_page.branch', { name: branchLabel });
        }
        return this._flowDisplayName();
    }
    _breadcrumbTrail() {
        const branchLabel = this._branchDisplayLabel();
        if (branchLabel.length === 0) {
            return [];
        }
        if (typeof this.flowId !== 'string' || this.flowId.trim().length === 0) {
            throw new Error('chat-page: flowId required for branch breadcrumb trail');
        }
        return [{
            label: this._flowDisplayName(),
            routeKey: 'flow_chat',
            params: { flowId: this.flowId },
        }];
    }
    _back() { this.navigate('list', {}); }
    _sessionId() {
        const renderer = this._renderer();
        const rendererContext = renderer === null ? undefined : renderer.contextId;
        const ownContext = presentText(this._contextId);
        const contextId = ownContext.length > 0 ? ownContext : presentText(rendererContext);
        return contextId ? `${this.flowId}:${contextId}` : '';
    }
    _openHistory() {
        const sessionId = this._sessionId();
        if (!sessionId) {
            throw new Error('chat-page: durable history requires an active session');
        }
        this.openModal('flows.durable_history', { sessionId });
    }

    _onBrowserPreviewOpen(e: CustomEvent) {
        e.preventDefault();
        const detail = e.detail && typeof e.detail === 'object' ? e.detail : {};
        const viewerUrl = typeof detail.viewerUrl === 'string' ? detail.viewerUrl : '';
        this.openModal('flows.browser_preview', {
            viewerUrl,
            sessionId: typeof detail.sessionId === 'string' ? detail.sessionId : '',
            currentUrl: typeof detail.currentUrl === 'string' ? detail.currentUrl : '',
            status: typeof detail.status === 'string' ? detail.status : '',
        });
    }
    /** Кнопки «трейс»/«логи» у ответа ассистента: модалки по session_id и task_id хода. */
    _onOpenObservability(event: CustomEvent) {
        const detail = event.detail;
        if (!detail || (detail.kind !== 'tracing' && detail.kind !== 'logs')) {
            throw new Error('chat-page: flow-ui-open-observability requires kind tracing|logs');
        }
        if (typeof detail.contextId !== 'string' || detail.contextId === '') {
            throw new Error('chat-page: flow-ui-open-observability requires contextId');
        }
        const props: { sessionId: string; taskId?: string } = { sessionId: `${this.flowId}:${detail.contextId}` };
        if (typeof detail.taskId === 'string' && detail.taskId !== '') props.taskId = detail.taskId;
        this.openModal(detail.kind === 'tracing' ? 'flows.tracing' : 'flows.logs', props);
    }
    _editor() {
        if (this.branchId && this.branchId !== 'base') this.navigate('flow_editor_branch', { flowId: this.flowId, branchId: this.branchId });
        else this.navigate('flow_editor', { flowId: this.flowId });
    }
    async _resetContext() {
        const renderer = this._renderer();
        if (!renderer) throw new Error('chat-page: platform-flow-ui is required for New screen');
        // flow-ui-ready синхронизирует URL и для сброса, и для первого открытия.
        await renderer.startNewContext();
    }

    /** Keep the branch in the session URL so reload and New screen stay on it. */
    _navigateToSession(sessionId: string, flowId = this.flowId, branchId = this._branch()) {
        if (branchId !== 'default') this.navigate('flow_chat_branch_session', { flowId, branchId, sessionId });
        else this.navigate('flow_chat_session', { flowId, sessionId });
    }

    _syncPageMode() {
        const renderer = this._renderer();
        if (renderer) this._conversation = renderer.conversationPage;
    }

    _onReady(event: CustomEvent) {
        this._syncPageMode();
        const contextId = presentText(event.detail?.contextId);
        if (!contextId) throw new Error('chat-page: flow-ui-ready requires contextId');
        const sessionId = `${this.flowId}:${contextId}`;
        if (this.sessionId === sessionId) return;
        this._navigateToSession(sessionId);
    }

    override render(): TemplateResult {
        const action = this._conversation ? this.t('chat_page.new_chat') : this.t('chat_page.restart');
        const hint = this._conversation ? this.t('chat_page.new_chat_hint') : this.t('chat_page.restart_hint');
        return html`
            <flow-ui-workspace user-id=${this._userId.value}
                .createSessionLabel=${action} .createSessionHint=${hint}
                @flow-ui-session-select=${(event: CustomEvent<ChatSession>) => this._navigateToSession(event.detail.session_id, event.detail.flow_id, event.detail.branch_id)}>
                <div class="chat-topbar" slot="toolbar">
                    <platform-breadcrumbs
                        compact
                        current-label=${this._breadcrumbCurrentLabel()}
                        .trail=${this._breadcrumbTrail()}
                    ></platform-breadcrumbs>
                    <div class="actions">
                        <platform-button
                            variant="ghost"
                            density="compact"
                            icon-only
                            title=${this.t('platform_chat.btn_history')}
                            aria-label=${this.t('platform_chat.btn_history')}
                            ?disabled=${!this._contextId}
                            @click=${() => this._openHistory()}
                        >
                            <platform-icon name="trace-timeline" size="15"></platform-icon>
                        </platform-button>
                        <platform-button variant="secondary" density="compact" ?icon-only=${this._compactToolbar}
                            aria-label=${this.t('chat_page.interface_editor')} title=${this.t('chat_page.interface_editor')}
                            @click=${(event: Event) => leaveChatWorkspace(event, () => this._editor())}>
                            <platform-icon name="edit" size="15"></platform-icon>${this._compactToolbar ? nothing : ` ${this.t('chat_page.interface_editor')}`}
                        </platform-button>
                    </div>
                </div>
                <platform-flow-ui
                    flow-id=${this.flowId}
                    branch-id=${this._branch()}
                    context-id=${this._contextId}
                    company-id=${this._companyId.value}
                    user-id=${this._userId.value}
                    model-picker
                    base-url="/flows"
                    display="page"
                    profile="spa"
                    theme="auto"
                    @flow-ui-ready=${this._onReady}
                    @flow-ui-navigation=${this._syncPageMode}
                    @flow-ui-state-changed=${this._syncPageMode}
                    @browser-preview-open=${this._onBrowserPreviewOpen}
                    @flow-ui-open-observability=${this._onOpenObservability}
                ></platform-flow-ui>
            </flow-ui-workspace>
        `;
    }
}

customElements.define('flows-chat-page', ChatPage);
