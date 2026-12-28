/** User-facing Flow UI host. Chat is only the default document template. */

import { forgetMobileChat, mobileChatFor, rememberMobileChat } from '@platform/lib/utils/mobile-chat.js';
import { mobileShell } from '@platform/lib/utils/mobile-shell.js';
import { chatSessionRoute } from '../_helpers/chat-route.js';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import { css, html, nothing } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import '@platform/lib/components/platform-breadcrumbs.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import { leaveChatWorkspace, type FlowUiWorkspace } from '@platform/lib/components/flow-ui-workspace.js';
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
        _mobile: { state: true },
        _toolsOpen: { state: true },
    }
    declare flowId: string;
    declare branchId: string;
    declare sessionId: string;
    declare _contextId: string;
    declare _conversation: boolean;
    declare _mobile: boolean;
    declare private _toolsOpen: boolean;

    static override styles: CSSResultGroup = [PlatformPage.styles, css`
        :host { flex: 1; min-width: 0; min-height: 0; height: 100%; display: flex; flex-direction: column; overflow: hidden; }
        .chat-topbar {
            padding: var(--space-1) var(--island-page-inset);
            margin: 0;
        }
        .chat-topbar h1 {
            margin: 0; font-size: var(--text-lg); font-weight: var(--font-semibold);
            line-height: var(--leading-tight); letter-spacing: var(--tracking-tight);
            overflow: hidden; white-space: nowrap; text-overflow: ellipsis;
        }
        .agent-switch { justify-content: center; }
        .agent-switch .label {
            display: flex; align-items: center; justify-content: center;
            font-size: var(--text-ui); font-weight: var(--font-semibold); line-height: 1.25;
            flex: 1; color: var(--text-primary); letter-spacing: var(--tracking-tight);
        }
        /* Balance the second trailing action. Yield this space first for long names. */
        .label::before { content: ''; flex: 0 1 var(--platform-bottom-nav-tap-target); }
        .label span {
            flex: none; max-width: calc(100% - var(--space-5));
            display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2;
            white-space: normal; text-wrap: balance; overflow: hidden; overflow-wrap: anywhere;
        }
        .label platform-icon { flex: none; margin-inline-start: var(--space-1); color: var(--text-secondary); }
        .utilities { display: flex; justify-content: center; flex-wrap: wrap; gap: var(--space-1); }
        platform-flow-ui[compact-tools]::part(tools) { display: none; }
    `];
    private _flows: ControllerFor<'flows/flows'>;
    private readonly _owner: SelectController<{ userId: string; companyId: string } | null>;

    constructor() {
        super();
        this.flowId = '';
        this.branchId = 'base';
        this.sessionId = '';
        this._contextId = '';
        this._conversation = false;
        this._mobile = false;
        this._toolsOpen = false;
        this._flows = this.useResource('flows/flows');
        this._owner = this.select(({ auth }) => {
            // Logout clears the user before the shell unmounts this page. A company
            // switch changes activeCompanyId before the current document unloads.
            if (!auth.user) return null;
            const { user_id: userId, company_id: companyId } = auth.user;
            if (typeof userId !== 'string' || !userId.trim()) throw new Error('chat-page: user_id is required');
            if (typeof companyId !== 'string' || !companyId.trim()) throw new Error('chat-page: company_id is required');
            return { userId, companyId: companyId.trim() };
        });
    }

    override connectedCallback(): void {
        super.connectedCallback();
        const media = window.matchMedia('(max-width: 767px)');
        const sync = () => {
            this._mobile = media.matches;
            this._toolsOpen = false;
        };
        this.useDomEvent(media, 'change', sync);
        sync();
    }

    override willUpdate(changed: PropertyValues<this>): void {
        if (changed.has('flowId') || changed.has('sessionId')) {
            this._toolsOpen = false;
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
        if (this.flowId === 'lara') return 'Lara';
        const renderer = this._renderer();
        const title = renderer?.interface?.flow_id === this.flowId ? renderer.assistantName : '';
        return title || this._flow()?.name?.trim() || this.t('routes.flow_chat');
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
        const title = this.renderRoot.querySelector<FlowUiWorkspace>('flow-ui-workspace')?.sessionTitle;
        if (title) return title;
        if (!this._conversation) return this._flowDisplayName();
        return this.t(this._renderer()?.store.orderedTasks().length ? 'routes.flow_chat' : 'chat_page.new_chat');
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
    _sessionId() {
        const renderer = this._renderer();
        const rendererContext = renderer === null ? undefined : renderer.contextId;
        const ownContext = presentText(this._contextId);
        const contextId = ownContext.length > 0 ? ownContext : presentText(rendererContext);
        return contextId ? `${this.flowId}:${contextId}` : '';
    }
    async _openHistory() {
        const sessionId = this._sessionId();
        if (!sessionId) {
            throw new Error('chat-page: durable history requires an active session');
        }
        await import('../modals/observability.js');
        if (!this.isConnected) return;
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
    async _onOpenObservability(event: CustomEvent) {
        const detail = event.detail;
        if (!detail || (detail.kind !== 'tracing' && detail.kind !== 'logs')) {
            throw new Error('chat-page: flow-ui-open-observability requires kind tracing|logs');
        }
        if (typeof detail.contextId !== 'string' || detail.contextId === '') {
            throw new Error('chat-page: flow-ui-open-observability requires contextId');
        }
        const props: { sessionId: string; taskId?: string } = { sessionId: `${this.flowId}:${detail.contextId}` };
        if (typeof detail.taskId === 'string' && detail.taskId !== '') props.taskId = detail.taskId;
        await import('../modals/observability.js');
        if (!this.isConnected) return;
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
    _navigateToSession(sessionId: string, flowId = this.flowId, branchId = this._branch(), replace = false) {
        const { route, params } = chatSessionRoute(flowId, branchId, sessionId);
        this.navigate(route, params, { replace });
    }

    private _onOpenFailure(event: CustomEvent<{ operation?: string; error: unknown }>) {
        const owner = this._owner.value;
        if (!owner || !mobileShell || !this._contextId) return;
        const { operation, error } = event.detail;
        if (event.type !== 'flow-ui-unavailable' && !(operation === 'open' && error instanceof Error
            && 'status' in error && error.status === 403)) return;
        const saved = mobileChatFor(owner.userId, owner.companyId);
        if (saved?.flowId !== this.flowId || saved.branchId !== this._branch() || saved.contextId !== this._contextId) return;
        forgetMobileChat();
        this.navigate('agent_picker', {}, { replace: true });
    }

    _syncPageMode() {
        const renderer = this._renderer();
        if (renderer) this._conversation = renderer.conversationPage;
    }

    _onReady(event: CustomEvent) {
        const owner = this._owner.value;
        if (!owner) return;
        this._syncPageMode();
        this.requestUpdate();
        const contextId = presentText(event.detail?.contextId);
        if (!contextId) throw new Error('chat-page: flow-ui-ready requires contextId');
        if (mobileShell) rememberMobileChat({
            ...owner,
            flowId: this.flowId, branchId: this._branch(), contextId,
        });
        const sessionId = `${this.flowId}:${contextId}`;
        if (this.sessionId === sessionId) return;
        // Replace the sessionless URL so Back does not create another empty chat.
        this._navigateToSession(sessionId, this.flowId, this._branch(), !this.sessionId);
    }

    private _mobileToolbar() {
        const name = this._flowDisplayName();
        const branch = this._branchDisplayLabel();
        return html`
            <platform-button density="touch" variant="ghost" class="agent-switch" slot="toolbar"
                aria-label=${this.t('chat_page.switch_agent', { name })} title=${name}
                @click=${(event: Event) => leaveChatWorkspace(event, () => this.navigate('agent_picker'))}>
                <span class="label">
                    <span>${branch ? `${name} · ${branch}` : name}</span>
                    <platform-icon name="chevron-down" size="16"></platform-icon>
                </span>
            </platform-button>
            <platform-button slot="actions" class="tools" density="touch" icon-only variant="ghost"
                aria-label=${this.t('chat_page.tools')} aria-expanded=${String(this._toolsOpen)}
                @click=${() => { this._toolsOpen = !this._toolsOpen; }}>
                <platform-icon name="more-vertical" size="20"></platform-icon>
            </platform-button>
            ${this._toolsOpen ? html`<div class="utilities" slot="utilities">
                <platform-button class="profile" density="touch" variant="ghost" @click=${() => {
                    this._toolsOpen = false;
                    this.openBottomSheet('platform.service_switcher');
                }}>
                    <platform-icon name="user" size="18"></platform-icon>${this.t('bottom_nav.profile')}
                </platform-button>
                <platform-button density="touch" variant="ghost" ?disabled=${!this._contextId} @click=${() => this._openHistory()}>
                    <platform-icon name="trace-timeline" size="18"></platform-icon>${this.t('platform_chat.btn_history')}
                </platform-button>
                <platform-button density="touch" variant="ghost" @click=${(event: Event) => leaveChatWorkspace(event, () => this._editor())}>
                    <platform-icon name="edit" size="18"></platform-icon>${this.t('flows_home.flow_edit')}
                </platform-button>
            </div>` : nothing}
        `;
    }

    private _desktopToolbar() {
        const name = this._flowDisplayName();
        return html`<page-header class="chat-topbar" slot="toolbar">
            <h1 slot="title" title=${name} dir="auto">${name}</h1>
            <platform-breadcrumbs slot="breadcrumbs"
                compact
                current-label=${this._breadcrumbCurrentLabel()}
                .trail=${this._breadcrumbTrail()}
            ></platform-breadcrumbs>
            <platform-button slot="actions"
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
            <platform-button slot="actions" variant="secondary" density="compact" icon-only
                aria-label=${this.t('chat_page.interface_editor')} title=${this.t('chat_page.interface_editor')}
                @click=${(event: Event) => leaveChatWorkspace(event, () => this._editor())}>
                <platform-icon name="edit" size="15"></platform-icon>
            </platform-button>
        </page-header>`;
    }

    override render(): TemplateResult {
        const owner = this._owner.value;
        if (!owner) return html``;
        const action = this._conversation ? this.t('chat_page.new_chat') : this.t('chat_page.restart');
        const hint = this._conversation ? this.t('chat_page.new_chat_hint') : this.t('chat_page.restart_hint');
        return html`
            <flow-ui-workspace user-id=${owner.userId}
                .createSessionLabel=${action} .createSessionHint=${hint}
                @flow-ui-session-title=${() => this.requestUpdate()}
                @flow-ui-session-select=${(event: CustomEvent<ChatSession>) => this._navigateToSession(event.detail.session_id, event.detail.flow_id, event.detail.branch_id)}>
                ${this._mobile ? this._mobileToolbar() : this._desktopToolbar()}
                <platform-flow-ui
                    ?compact-tools=${this._mobile && !this._toolsOpen}
                    flow-id=${this.flowId}
                    branch-id=${this._branch()}
                    context-id=${this._contextId}
                    company-id=${owner.companyId}
                    user-id=${owner.userId}
                    model-picker
                    base-url="/flows"
                    display="page"
                    profile="spa"
                    theme="auto"
                    @flow-ui-ready=${this._onReady}
                    @flow-ui-unavailable=${this._onOpenFailure}
                    @flow-ui-error=${this._onOpenFailure}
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
