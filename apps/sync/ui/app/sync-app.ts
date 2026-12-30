/**
 * SyncApp — PlatformApp для сервиса Sync.
 *
 * Все доменные операции описаны фабриками в `apps/sync/ui/events/resources/*.resource.js`.
 * Транспорт операций — `transport: 'ws'` (Centrifugo `/realtime`,
 * кадр PlatformEvent), REST — байт-в-байт зеркало для CLI / SDK /
 * гостевых сценариев. Push — тот же PlatformEvent через Centrifugo.
 *
 * Маршруты задаются через `createRouterEffect`; рендер страниц — switch по
 * `routeKey` в `renderRoute`.
 */

import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { PlatformEvent } from '@platform/lib/events/contract.js';
import { html, css } from 'lit';
import type {CSSResultGroup, PropertyValues} from 'lit';
import { PlatformApp } from '@platform/lib/base/PlatformApp.js';
import { CoreEvents } from '@platform/lib/events/index.js';
import { createRouterEffect } from '@platform/lib/events/effects/router.effect.js';

import { namespacesResource, namespaceUpdateOp } from '../events/resources/namespaces.resource.js';
import { workQueueMembersListOp, workQueuesResource } from '@platform/lib/events/resources/work-queues.resource.js';
import { syncSupportConfirmOp, syncSupportDeskOp, syncSupportPreviewsOp, syncSupportResolveOp, syncSupportSearchOp } from '../events/resources/support.resource.js';
import { channelsResource, channelMarkReadOp, channelTypingOp, channelUpdateOp, channelAddMemberOp,
         channelMembersListOp, channelNotificationsUpdateOp, channelInvitePreviewOp, channelInviteJoinOp, channelInvitesGetOp, channelInvitesUpdateOp } from '../events/resources/channels.resource.js';
import {
    messagesResource,
    locateMessageOp,
    threadMessagesOp,
    messagesSendOp,
    messagesEditOp,
    messagesDeleteOp,
    messagesForwardOp,
    messagesReactOp,
    messagesPinOp,
    messagesTranscribeAudioOp,
    messagesTranscribeVideoOp,
    messagesTranscribeCallOp,
    messagesStoreSlice,
} from '../events/resources/messages.resource.js';
import { threadsResource } from '../events/resources/threads.resource.js';
import { companyMembersResource, sharedChannelsOp } from '../events/resources/members.resource.js';
import { presenceResource } from '../events/resources/presence.resource.js';
import { callDeviceOp, callTokenOp,
         callInviteOp, callAcceptOp, callDeclineOp, callHangupOp,
         callRecordingStartOp, callRecordingStopOp, callAdminTransferOp, callEmployeeInviteOp,
         callMediaOp, callLinkCreateOp,
         callJoinInfoOp,
         callJoinAcceptOp, callUiResource,
         channelCreateAdhocCallOp } from '../events/resources/calls.resource.js';
import { callPrefsSlice } from '../events/resources/call-prefs.resource.js';
import { catalogsListOp, documentsListOp, documentsSearchOp } from '@platform/lib/events/resources/office-documents-browse.resource.js';
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';
import { gitResourceUpsertOp, gitResourceGetOp } from '../events/resources/git-resources.resource.js';
import { chatUiResource } from '../events/resources/chat-ui.resource.js';
import { createSyncPersistEffect } from '../events/sync-persist.effect.js';
import { createSyncCallPrefsEffect } from '../events/sync-call-prefs.effect.js';
import { applyCompanyHostRedirectIfNeeded } from '@platform/lib/utils/company-host-guard.js';
import type { CompanyListEntry } from '@platform/lib/utils/company-host-guard.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type {
    SyncCallUiSlice,
    SyncChannelsSlice,
    SyncThreadsSlice,
} from '../events/sync.types.js';

function isSyncThreadsSlice(value: unknown): value is SyncThreadsSlice {
    return isPlainRecord(value);
}

function isSyncCallUiSlice(value: unknown): value is SyncCallUiSlice {
    return isPlainRecord(value);
}

function eventRecord(payload: unknown): Record<string, unknown> | null {
    return isPlainRecord(payload) ? payload : null;
}

function requireRecord(value: unknown, label: string): Record<string, unknown> {
    if (!isPlainRecord(value)) {
        throw new Error(`sync-app: ${label} required`);
    }
    return value;
}
import { COMPANIES_EVENTS } from '@platform/lib/events/reducers/companies.js';
import { TEAM_EVENTS } from '@platform/lib/events/reducers/team.js';
import { openPlatformLaraAssistant } from '@platform/lib/flow-ui/shell/preferences.js';
import { buildSyncAssistantContext } from '../_helpers/platform-assistant-context.js';
import { SYNC_CALL_INCOMING, SYNC_CALL_ENDED } from '../events/types.js';

const SYNC_ROUTES = [
    { key: 'shell',             path: '',                titleKey: 'routes.shell' },
    { key: 'platform_services', path: 'services',        parent: 'shell', titleKey: 'routes.platform_services' },
    { key: 'support_inbox',     path: 'support/inbox',   parent: 'shell', titleKey: 'support.queue' },
    { key: 'support',           path: 'support',         parent: 'shell', titleKey: 'support.title' },
    { key: 'channel',           path: 'c/:channelId',    parent: 'shell', titleKey: 'routes.channel' },
    { key: 'calls_scheduled',   path: 'calls/scheduled', titleKey: 'routes.calls_scheduled' },
    { key: 'call_join',         path: 'join/:linkToken', titleKey: 'routes.call_join' },
    { key: 'channel_join',      path: 'join-channel/:linkToken', titleKey: 'routes.channel_join' },
];

/**
 * Нижняя навигация (mobile shell 2026): Channels (home), Calls scheduled, Profile.
 * Видна только на ≤767px. Скрыта на полноэкранных экранах: `call_join` (гость),
 * `channel` (открытый чат — назад через шапку).
 */
const SYNC_BOTTOM_NAV_ITEMS = [
    { key: 'channels', routeKey: 'shell',           icon: 'chat',       labelKey: 'bottom_nav.channels' },
    { key: 'calls',    routeKey: 'calls_scheduled', icon: 'phone-call', labelKey: 'bottom_nav.calls' },
    { key: 'profile',  sheet: 'platform.service_switcher', icon: 'user', labelKey: 'bottom_nav.profile' },
];

/** Канал (чат встречи / переписка): фокус на контенте, как на десктопе без второй строки вкладок. */
const SYNC_BOTTOM_NAV_HIDE_ON_ROUTES = ['call_join', 'channel'];

function companyListEntries(list: ReadonlyArray<{ company_id?: unknown; subdomain?: unknown }>): CompanyListEntry[] {
    return list.map((company) => {
        if (typeof company.company_id !== 'string' || company.company_id.length === 0) {
            throw new Error('sync: company list entry requires company_id');
        }
        if (company.subdomain !== undefined && typeof company.subdomain !== 'string') {
            throw new Error('sync: company subdomain must be a string');
        }
        if (typeof company.subdomain === 'string') {
            return { company_id: company.company_id, subdomain: company.subdomain };
        }
        return { company_id: company.company_id };
    });
}

export class SyncApp extends PlatformApp {
    static defaultI18nNamespace = 'sync';
    static bottomNavItems = SYNC_BOTTOM_NAV_ITEMS;
    static bottomNavHideOnRoutes = SYNC_BOTTOM_NAV_HIDE_ON_ROUTES;
    static platformAssistant = {
        branchId: 'sync',
        serviceId: 'sync',
        showLauncher: true,
    };
    private _authUserSel: SelectController<Record<string, unknown> | null>;
    private _channelsSliceSel: SelectController<SyncChannelsSlice | undefined>;
    private _threadsSliceSel: SelectController<SyncThreadsSlice | undefined>;
    private _callUiSel: SelectController<SyncCallUiSlice | undefined>;
    private _companiesListSel: SelectController<CompanyListEntry[]>;
    private _companiesLoadingSel: SelectController<boolean>;
    private _teamSel: SelectController<{ loading?: boolean; members?: unknown[] } | undefined>;
    private _incomingCallDispatched: Set<string>;
    private readonly _typingDeadline: SelectController<number | null>;
    private _typingPruneTimer: number | null = null;
    private readonly _wsLists = [channelsResource, companyMembersResource].map(resource => ({
        request: resource.events.LIST_REQUESTED,
        pending: this.select(state => {
            const list = resource.selectors.slice(state);
            return list.loading || list.refreshing;
        }),
    }));

    constructor() {
        super();
        this._incomingCallDispatched = new Set<string>();
        this._typingDeadline = this.select((s) => presenceResource.selectors.slice(s).nextPruneAt);
        this._authUserSel = this.select((s) => s.auth.user);
        this._channelsSliceSel = this.select(s => channelsResource.selectors.slice(s));
        this._threadsSliceSel = this.select((s) => isSyncThreadsSlice(s.syncThreads) ? s.syncThreads : undefined);
        this._callUiSel = this.select((s) => isSyncCallUiSlice(s.syncCallUi) ? s.syncCallUi : undefined);
        this._companiesListSel = this.select((s) => companyListEntries(s.companies.list));
        this._companiesLoadingSel = this.select((s) => s.companies.loading);
        this._teamSel = this.select((s) => s.team);
        this.useEvent(SYNC_CALL_INCOMING, (event) => this._onIncomingCall(event));
        this.useEvent(SYNC_CALL_ENDED, (event) => this._onCallEnded(event));
        this.useEvent(CoreEvents.WS_CONNECTED, () => this._onWsConnected());
        this.useEvent(CoreEvents.AUTH_COMPANY_SWITCHED, () => this._onCompanySwitched());
    }

    _onCompanySwitched() {
        this._incomingCallDispatched.clear();
        this.dispatch('sync/context/company_cleared', null);
        this.navigate('shell', {});
        this.dispatch(channelsResource.events.LIST_REQUESTED, null);
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        this._scheduleTypingPrune();
        const callUi = this._callUiSel.value;
        const callActive = callUi !== undefined && callUi.activeCall != null;
        const overlayExpanded = callActive && callUi.overlayMinimized !== true;
        this.toggleAttribute('data-call-active', callActive);
        if (overlayExpanded) {
            this.setAttribute('data-call-overlay-expanded', 'true');
            if (typeof document !== 'undefined') {
                document.documentElement.setAttribute('data-call-overlay-expanded', 'true');
            }
        } else {
            this.removeAttribute('data-call-overlay-expanded');
            if (typeof document !== 'undefined') {
                document.documentElement.removeAttribute('data-call-overlay-expanded');
            }
        }
        if (this.rendersUnauthenticated()) {
            return;
        }
        const auth = this._authSelect.value;
        applyCompanyHostRedirectIfNeeded(
            auth,
            this._companiesListSel.value,
            this._companiesLoadingSel.value === true,
            { loadCompanies: () => this.dispatch(COMPANIES_EVENTS.LOAD_REQUESTED, null) },
        );
        this._preloadTeamMembersIfNeeded();
    }

    _preloadTeamMembersIfNeeded() {
        const auth = this._authSelect.value;
        if (!auth || auth.status !== 'authenticated') {
            return;
        }
        const team = this._teamSel.value;
        if (!team || team.loading) {
            return;
        }
        if (Array.isArray(team.members) && team.members.length > 0) {
            return;
        }
        this.dispatch(TEAM_EVENTS.MEMBERS_LOAD_REQUESTED, null);
    }

    private _scheduleTypingPrune(): void {
        const deadline = this._typingDeadline.value;
        if (deadline === null || !this.isConnected) {
            this._cancelTypingPrune();
            return;
        }
        if (this._typingPruneTimer !== null) return;
        this._typingPruneTimer = window.setTimeout(() => {
            this._typingPruneTimer = null;
            this.dispatch(presenceResource.actions.pruneTyping, null);
            this._scheduleTypingPrune();
        }, Math.max(0, deadline - Date.now()));
    }

    private _cancelTypingPrune(): void {
        if (this._typingPruneTimer === null) return;
        window.clearTimeout(this._typingPruneTimer);
        this._typingPruneTimer = null;
    }

    override disconnectedCallback(): void {
        this._cancelTypingPrune();
        super.disconnectedCallback();
    }

    _resolveMyUserId() {
        const me = this._authUserSel.value;
        if (!me || typeof me.user_id !== 'string') return '';
        return me.user_id;
    }

    _onWsConnected() {
        // Начальные запросы уже ждут в очереди WebSocket. После обрыва
        // обновляем списки, включая участников, у которых истёк срок ожидания.
        for (const { request, pending } of this._wsLists) {
            if (!pending.value) this.dispatch(request, null);
        }
    }

    _onIncomingCall(event: PlatformEvent) {
        const p = eventRecord(event.payload);
        if (!p || typeof p.call_id !== 'string') return;
        const myId = this._resolveMyUserId();
        if (typeof p.initiator_user_id === 'string' && p.initiator_user_id === myId) return;
        if (this._incomingCallDispatched.has(p.call_id)) return;
        this._incomingCallDispatched.add(p.call_id);
        const channelId = typeof p.channel_id === 'string' ? p.channel_id : '';
        let callerUserId = '';
        if (typeof p.created_by_user_id === 'string') callerUserId = p.created_by_user_id;
        else if (typeof p.initiator_user_id === 'string') callerUserId = p.initiator_user_id;
        const callerDisplayName = typeof p.caller_display_name === 'string' ? p.caller_display_name : '';
        const channelDisplayName = typeof p.channel_display_name === 'string' ? p.channel_display_name : '';
        this.openModal('sync.call_incoming', {
            callId: p.call_id,
            channelId,
            callerUserId,
            callerDisplayName,
            channelDisplayName,
        });
    }

    _onCallEnded(event: PlatformEvent) {
        const p = eventRecord(event.payload);
        if (p && typeof p.call_id === 'string') {
            this._incomingCallDispatched.delete(p.call_id);
        }
    }

    static factories = [
        namespacesResource,
        namespaceUpdateOp,
        channelsResource,
        syncSupportResolveOp,
        syncSupportSearchOp,
        syncSupportConfirmOp,
        syncSupportDeskOp,
        syncSupportPreviewsOp,
        workQueuesResource,
        workQueueMembersListOp,
        channelMarkReadOp,
        channelTypingOp,
        channelUpdateOp,
        channelAddMemberOp,
        channelMembersListOp,
        channelNotificationsUpdateOp,
        channelInvitePreviewOp,
        channelInviteJoinOp,
        channelInvitesGetOp,
        channelInvitesUpdateOp,
        messagesResource,
        locateMessageOp,
        threadMessagesOp,
        messagesSendOp,
        messagesEditOp,
        messagesDeleteOp,
        messagesForwardOp,
        messagesReactOp,
        messagesPinOp,
        messagesTranscribeAudioOp,
        messagesTranscribeVideoOp,
        messagesTranscribeCallOp,
        messagesStoreSlice,
        threadsResource,
        companyMembersResource,
        sharedChannelsOp,
        presenceResource,
        callDeviceOp, callTokenOp,
        callInviteOp,
        callAcceptOp,
        callDeclineOp,
        callHangupOp,
        callRecordingStartOp,
        callRecordingStopOp,
        callAdminTransferOp,
        callEmployeeInviteOp,
        callMediaOp,
        callLinkCreateOp,
        callJoinInfoOp,
        callJoinAcceptOp,
        callUiResource,
        callPrefsSlice,
        channelCreateAdhocCallOp,
        platformFileCreateOp,
        catalogsListOp,
        documentsListOp,
        documentsSearchOp,
        gitResourceUpsertOp,
        gitResourceGetOp,
        chatUiResource,
    ];

    static override styles: CSSResultGroup = [
        PlatformApp.styles,
        css`
            .call-join-only {
                box-sizing: border-box;
                padding-block: var(--platform-safe-top) var(--platform-safe-bottom);
                flex: 1;
                min-width: 0;
                min-height: 0;
                display: flex;
                flex-direction: column;
                width: 100%;
                height: 100%;
                overflow: auto;
            }
        `,
    ];

    override getBaseUrl() {
        return '/sync';
    }

    /**
     * Вход по ссылке на звонок (/sync/join/...) — гость без cookie: /api/auth/me даёт 401,
     * иначе PlatformApp уводит на страницу логина до отрисовки join-страницы.
     */
    override rendersUnauthenticated() {
        if (typeof window === 'undefined') return false;
        return window.location.pathname.startsWith('/sync/join/');
    }

    override shouldRenderPlatformAssistant(routeKey: string | null) {
        return routeKey !== 'call_join';
    }

    override shouldShowAssistantLauncher(routeKey: string | null) {
        return routeKey !== 'channel' && routeKey !== 'calls_scheduled';
    }

    override async getPlatformAssistantContextVariables(routeKey: string, params: Record<string, string>) {
        return buildSyncAssistantContext(
            routeKey,
            params,
            requireRecord(this._channelsSliceSel.value, 'channelsState'),
            requireRecord(this._threadsSliceSel.value, 'threadsState'),
            requireRecord(this._callUiSel.value, 'callUiState'),
        );
    }

    override getRoutes() {
        return [];
    }

    override getServiceEffects() {
        return [
            createRouterEffect({ baseUrl: '/sync', routes: SYNC_ROUTES }),
            createSyncPersistEffect(),
            createSyncCallPrefsEffect(),
        ];
    }

    override renderRoute(routeKey: string | null, params: Record<string, string>) {
        if (routeKey === 'call_join') {
            return html`
                <div class="call-join-only">
                    <sync-call-join-page .linkToken=${params.linkToken}></sync-call-join-page>
                </div>
            `;
        }
        if (routeKey === 'channel_join') {
            return html`
                <div class="call-join-only">
                    <sync-join-channel-page .linkToken=${params.linkToken}></sync-join-channel-page>
                </div>
            `;
        }
        const fullHeight = routeKey === 'channel' || routeKey === 'calls_scheduled';
        return this.renderIsland(this._renderInner(routeKey, params), {
            sidebar: html`<sync-sidebar></sync-sidebar>`,
            padding: fullHeight ? 'none' : routeKey === 'shell' ? 'desktop' : 'md',
            contentNoScroll: fullHeight,
            safeBottom: routeKey === 'channel',
        });
    }

    _renderInner(routeKey: string | null, params: Record<string, string>) {
        switch (routeKey) {
            case 'platform_services':
                return html`<platform-services-page></platform-services-page>`;
            case 'shell':
                return html`<sync-shell-page></sync-shell-page>`;
            case 'support_inbox':
                return html`<sync-support-inbox></sync-support-inbox>`;
            case 'support':
                return html`<sync-support-page></sync-support-page>`;
            case 'channel':
                return html`<sync-channel-page .channelId=${params.channelId}></sync-channel-page>`;
            case 'calls_scheduled':
                return html`
                    <platform-calendar meetings-only>
                        <platform-button slot="actions" variant="ghost" icon="sparkle" icon-only
                            title=${this.t('chat_header.action_assistant')}
                            aria-label=${this.t('chat_header.action_assistant')}
                            @click=${openPlatformLaraAssistant}></platform-button>
                    </platform-calendar>
                `;
            default:
                return html`<sync-shell-page></sync-shell-page>`;
        }
    }

}

customElements.define('sync-app', SyncApp);
