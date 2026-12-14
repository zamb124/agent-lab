/**
 * flows-sessions-modal — список сессий и фильтры.
 *
 * Источник — useResource('flows/sessions'). Открытие сессии —
 * `this.navigate('flow_chat_session', { flowId, sessionId })`.
 */

import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { TeamState } from '@platform/lib/events/reducers/team.js';
import type { ResourceController } from '@platform/lib/base/use-resource.js';
import { html, css, nothing } from 'lit';
import { PlatformModal } from '@platform/lib/components/glass-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import { renderLoadError } from '@platform/lib/components/platform-empty-state.js';
import { responsiveTableStyles } from '@platform/lib/styles/shared/records.styles.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-date-picker.js';
import { PlatformSearchableCombobox } from '@platform/lib/components/platform-searchable-combobox.js';
import { asArray, asString, isPlainObject } from '../_helpers/flows-resolvers.js';
import { flowSessionRoute } from '../_helpers/flow-session-route.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues} from 'lit';

export class FlowsSessionsModal extends PlatformModal {
    static modalKind = 'flows.sessions';
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        ...PlatformModal.properties,
        flowId: { type: String },
        _filterUserId: { type: String, state: true },
        _filterFlowId: { type: String, state: true },
        _filterBranchId: { type: String, state: true },
        _dateFromValue: { state: true },
        _dateToValue: { state: true },
    }
    declare flowId: string;
    declare _filterUserId: string;
    declare _filterFlowId: string;
    declare _filterBranchId: string;
    declare _dateFromValue: unknown;
    declare _dateToValue: unknown;

    static override styles: CSSResultGroup = [
        PlatformModal.styles,
        responsiveTableStyles,
        css`
            :host {
                --modal-width: min(1180px, calc(100vw - 24px));
                --flows-sessions-filter-gap: var(--space-2);
            }
            .flows-sessions-body {
                min-width: 0;
                min-height: 0;
                height: 100%;
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
            }
            .flows-sessions-filters {
                min-width: 0;
                padding: var(--space-3);
                border: 1px solid var(--border-subtle);
                border-radius: var(--radius-xl);
                background: var(--glass-solid-subtle);
            }
            .flows-sessions-filters-one-row {
                display: flex;
                flex-wrap: wrap;
                gap: var(--flows-sessions-filter-gap);
                align-items: stretch;
                min-width: 0;
            }
            .flows-sessions-filter {
                min-width: 0;
                flex: 1 1 13rem;
            }
            .flows-sessions-filter--branch {
                flex: 0.8 1 10rem;
            }
            .flows-sessions-filter--date {
                flex: 1 1 12rem;
            }
            .flows-sessions-filter platform-field,
            .flows-sessions-filter platform-date-picker,
            .flows-sessions-filter platform-searchable-combobox {
                width: 100%;
                min-width: 0;
                max-width: 100%;
                display: block;
            }
            .flows-sessions-filter-actions {
                flex: 0 0 auto;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                gap: var(--space-2);
                margin-left: auto;
            }
            .flows-sessions-col-session {
                width: 40%;
            }
            .flows-sessions-col-flow {
                width: 20%;
            }
            .flows-sessions-col-last {
                width: 22%;
            }
            .flows-sessions-col-actions {
                width: 18%;
            }
            @media (max-width: 760px) {
                .flows-sessions-filters {
                    padding: var(--space-2);
                    border-radius: var(--radius-lg);
                }
                .flows-sessions-filter {
                    flex-basis: 100%;
                }
                .flows-sessions-filter-actions {
                    width: 100%;
                    margin-left: 0;
                    justify-content: flex-end;
                }
            }
        `,
    ];
    private _sessions: ResourceController;
    private _flows: ResourceController;
    private _teamSel: SelectController<TeamState>;

    constructor() {
        super();
        this.size = 'xl';
        this.flowId = '';
        this._filterUserId = '';
        this._filterFlowId = '';
        this._filterBranchId = '';
        this._dateFromValue = null;
        this._dateToValue = null;
        this._sessions = this.useResource('flows/sessions');
        this._flows = this.useResource('flows/flows');
        this._teamSel = this.select((s) => s.team);
    }

    _userFilterOptions() {
        const team = this._teamSel.value;
        const members =
            team && typeof team === 'object' && Array.isArray(team.members) ? team.members : [];
        const out = [];
        for (const m of members) {
            if (!m || typeof m !== 'object') {
                continue;
            }
            const uid = m.user_id;
            if (typeof uid !== 'string' || uid.length === 0) {
                continue;
            }
            let label = uid;
            if (typeof m.name === 'string' && m.name.length > 0) {
                if (typeof m.email === 'string' && m.email.length > 0) {
                    label = `${m.name} — ${m.email}`;
                } else {
                    label = m.name;
                }
            } else if (typeof m.email === 'string' && m.email.length > 0) {
                label = m.email;
            }
            out.push({ value: uid, label });
        }
        return out;
    }

    _flowFilterOptions() {
        const items = asArray(this._flows.items);
        const out = [];
        for (const f of items) {
            if (!isPlainObject(f)) {
                continue;
            }
            const id = f.flow_id;
            if (typeof id !== 'string' || id.length === 0) {
                continue;
            }
            let label = id;
            if (typeof f.name === 'string' && f.name.length > 0) {
                label = f.name;
            }
            out.push({ value: id, label });
        }
        return out;
    }

    _onUserFilterCombobox(e: CustomEvent) {
        const d = e.detail;
        if (d && typeof d === 'object' && 'value' in d) {
            const v = d.value;
            this._filterUserId = typeof v === 'string' ? v : '';
        }
    }

    _onFlowFilterCombobox(e: CustomEvent) {
        const d = e.detail;
        if (d && typeof d === 'object' && 'value' in d) {
            const v = d.value;
            this._filterFlowId = typeof v === 'string' ? v : '';
        }
    }

    _buildLoadPayload() {
        const payload: Record<string, string | number> = { limit: 200 };
        if (this._filterUserId.length > 0) {
            payload.user_id = this._filterUserId;
        }
        if (this._filterFlowId.length > 0) {
            payload.flow_id = this._filterFlowId;
        }
        if (this._filterBranchId.length > 0) {
            payload.branch_id = this._filterBranchId;
        }
        if (this._dateFromValue !== null && typeof this._dateFromValue === 'string' && this._dateFromValue.length > 0) {
            payload.date_from = this._dateFromValue;
        }
        if (this._dateToValue !== null && typeof this._dateToValue === 'string' && this._dateToValue.length > 0) {
            payload.date_to = this._dateToValue;
        }
        return payload;
    }

    _loadSessions() {
        this._sessions.load(this._buildLoadPayload());
    }

    _applyFromUi() {
        const root = this.renderRoot;
        if (root) {
            for (const el of root.querySelectorAll('platform-searchable-combobox')) {
                if (!(el instanceof PlatformSearchableCombobox)) {
                    throw new Error('flows-sessions-modal: searchable combobox required');
                }
                el.flush();
            }
        }
        this._loadSessions();
    }

    _resetFilters() {
        this._filterUserId = '';
        this._filterFlowId = this.flowId;
        this._filterBranchId = '';
        this._dateFromValue = null;
        this._dateToValue = null;
        this._loadSessions();
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated?.(changed);
        if (changed.has('flowId')) {
            this._filterFlowId = this.flowId;
            this._loadSessions();
        }
    }

    _sessionId(session: unknown) {
        return isPlainObject(session) ? asString(session.session_id).trim() : '';
    }

    _open(session: unknown) {
        const route = flowSessionRoute(session);
        if (!route) return;
        this.navigate(route.routeKey, route.params);
        this.close();
    }

    async _openDurableHistory(session: unknown) {
        const sessionId = this._sessionId(session);
        if (sessionId.length === 0) {
            return;
        }
        await import('../modals/observability.js');
        if (!this.isConnected) return;
        this.openModal('flows.durable_history', { sessionId });
    }

    async _delete(session: unknown) {
        const sessionId = this._sessionId(session);
        if (sessionId.length === 0) {
            return;
        }
        const ok = await platformConfirm(
            this.t('sessions_modal.delete_message', { id: sessionId }),
            {
                title: this.t('sessions_modal.delete_title'),
                variant: 'danger',
                confirmVariant: 'danger',
                confirmText: this.t('sessions_modal.delete_btn'),
                cancelText: this.t('common.action_cancel'),
            },
        );
        if (!ok) {
            return;
        }
        await this._sessions.remove(sessionId);
    }

    _formatLastActivity(s: unknown) {
        if (!isPlainObject(s)) {
            return this.t('sessions_modal.col_last_empty');
        }
        const raw = s.last_activity;
        if (raw === null || raw === undefined) {
            return this.t('sessions_modal.col_last_empty');
        }
        if (typeof raw === 'string' && raw.length > 0) {
            const d = new Date(raw);
            if (Number.isNaN(d.getTime())) {
                return this.t('sessions_modal.col_last_empty');
            }
            return new Intl.DateTimeFormat(undefined, {
                dateStyle: 'short',
                timeStyle: 'short',
            }).format(d);
        }
        return this.t('sessions_modal.col_last_empty');
    }

    _onDateFrom(e: CustomEvent) {
        const d = e.detail;
        if (d && typeof d === 'object' && 'value' in d) {
            this._dateFromValue = d.value;
        }
    }

    _onDateTo(e: CustomEvent) {
        const d = e.detail;
        if (d && typeof d === 'object' && 'value' in d) {
            this._dateToValue = d.value;
        }
    }

    _renderRows() {
        const items = asArray(this._sessions.items);
        if (this._sessions.loading) {
            return html`<tr><td colspan="4"><platform-empty-state compact loading></platform-empty-state></td></tr>`;
        }
        if (this._sessions.error) {
            return html`<tr><td colspan="4">
                ${renderLoadError(this.t('sessions_modal.load_error'), this.t('flows_sidebar.retry'), this._applyFromUi)}
            </td></tr>`;
        }
        if (!items.length) {
            const filtered = this._filterUserId || this._filterBranchId || this._dateFromValue || this._dateToValue || this._filterFlowId !== this.flowId;
            return html`<tr><td colspan="4">
                <platform-empty-state compact icon="chat" title=${this.t(filtered ? 'sessions_modal.no_matches' : 'sessions_modal.empty')}>
                    ${filtered ? html`<platform-button variant="secondary" @click=${this._resetFilters}>${this.t('sessions_modal.filter_reset')}</platform-button>` : nothing}
                </platform-empty-state>
            </td></tr>`;
        }
        const names = new Map(this._flowFilterOptions().map(({ value, label }) => [value, label]));
        return items.map((s) => {
            const route = flowSessionRoute(s);
            const id = this._sessionId(s);
            const flowId = isPlainObject(s) ? asString(s.flow_id) : '';
            const firstMessage = isPlainObject(s) ? asString(s.first_message).trim() : '';
            return html`
            <tr data-session-id=${id}>
                <td class="flows-sessions-col-session" data-label=${this.t('sessions_modal.col_session')}>
                    ${id ? html`
                        <details class="record-details">
                            <summary dir="auto">${firstMessage || this.t('sessions_modal.conversation')}</summary>
                            <code class="record-key">${id}</code>
                        </details>` : nothing}
                    ${route ? nothing : html`<div>${this.t('sessions_modal.incomplete')}</div>`}
                </td>
                <td class="flows-sessions-col-flow" data-label=${this.t('sessions_modal.col_flow')}>
                    ${names.has(flowId) ? names.get(flowId) : flowId}
                    ${route?.routeKey === 'flow_chat_branch_session' ? html`<div>${this.t('chat_page.branch', { name: route.params.branchId })}</div>` : nothing}
                </td>
                <td class="flows-sessions-col-last" data-label=${this.t('sessions_modal.col_last')}>${this._formatLastActivity(s)}</td>
                <td class="record-controls flows-sessions-col-actions" data-label=${this.t('sessions_modal.col_actions')}>
                    <div class="record-actions">
                        <platform-button
                            icon-only
                            variant="primary"
                            title=${this.t('sessions_modal.continue_aria')}
                            aria-label=${this.t('sessions_modal.continue_aria')}
                            data-action="resume"
                            ?disabled=${!route}
                            @click=${() => this._open(s)}
                        >
                            <platform-icon name="chat" size="18"></platform-icon>
                        </platform-button>
                        <platform-button
                            icon-only
                            variant="secondary"
                            title=${this.t('sessions_modal.history_aria')}
                            aria-label=${this.t('sessions_modal.history_aria')}
                            ?disabled=${!id}
                            @click=${() => this._openDurableHistory(s)}
                        >
                            <platform-icon name="trace-timeline" size="18"></platform-icon>
                        </platform-button>
                        <platform-button
                            icon-only
                            variant="ghost"
                            title=${this.t('sessions_modal.delete_btn')}
                            aria-label=${this.t('sessions_modal.delete_btn')}
                            ?disabled=${!id}
                            @click=${() => this._delete(s)}
                        >
                            <platform-icon name="trash" size="14"></platform-icon>
                        </platform-button>
                    </div>
                </td>
            </tr>
            `;
        });
    }

    override renderHeader() {
        return this.t('sessions_modal.modal_title');
    }

    override renderBody() {
        return html`
            <div class="flows-sessions-body">
                <div class="flows-sessions-filters" part="filters">
                    <div class="flows-sessions-filters-one-row">
                        <platform-searchable-combobox
                            class="flows-sessions-filter"
                            density="compact"
                            .value=${this._filterUserId}
                            .options=${this._userFilterOptions()}
                            .label=${this.t('sessions_modal.filter_user')}
                            placeholder=${this.t('sessions_modal.filter_empty')}
                            emptyLabel=${this.t('sessions_modal.filter_empty')}
                            aria-label=${this.t('sessions_modal.filter_user_aria')}
                            @change=${this._onUserFilterCombobox}
                        ></platform-searchable-combobox>
                        <platform-searchable-combobox
                            class="flows-sessions-filter"
                            density="compact"
                            .value=${this._filterFlowId}
                            .options=${this._flowFilterOptions()}
                            .label=${this.t('sessions_modal.filter_flow')}
                            placeholder=${this.t('sessions_modal.filter_empty')}
                            emptyLabel=${this.t('sessions_modal.filter_empty')}
                            aria-label=${this.t('sessions_modal.filter_flow_aria')}
                            @change=${this._onFlowFilterCombobox}
                        ></platform-searchable-combobox>
                        <platform-field
                            class="flows-sessions-filter flows-sessions-filter--branch"
                            type="string"
                            mode="edit"
                            pill-density="compact"
                            .value=${this._filterBranchId}
                            .label=${this.t('sessions_modal.filter_branch')}
                            .placeholder=${this.t('sessions_modal.filter_empty')}
                            @change=${(e: CustomEvent) => {
                                this._filterBranchId = e.detail.value;
                            }}
                        ></platform-field>
                        <div class="flows-sessions-filter flows-sessions-filter--date">
                            <platform-date-picker
                                compact
                                mode="datetime"
                                .label=${this.t('sessions_modal.filter_date_from')}
                                .value=${this._dateFromValue}
                                @change=${this._onDateFrom}
                            ></platform-date-picker>
                        </div>
                        <div class="flows-sessions-filter flows-sessions-filter--date">
                            <platform-date-picker
                                compact
                                mode="datetime"
                                .label=${this.t('sessions_modal.filter_date_to')}
                                .value=${this._dateToValue}
                                @change=${this._onDateTo}
                            ></platform-date-picker>
                        </div>
                        <div class="flows-sessions-filter-actions">
                            <platform-button
                                variant="primary"
                                title=${this.t('sessions_modal.filter_apply_aria')}
                                aria-label=${this.t('sessions_modal.filter_apply_aria')}
                                @click=${() => this._applyFromUi()}
                            >
                                ${this.t('sessions_modal.filter_apply')}
                            </platform-button>
                            <platform-button
                                variant="secondary"
                                title=${this.t('sessions_modal.filter_reset_aria')}
                                aria-label=${this.t('sessions_modal.filter_reset_aria')}
                                @click=${() => this._resetFilters()}
                            >
                                ${this.t('sessions_modal.filter_reset')}
                            </platform-button>
                        </div>
                    </div>
                </div>
                <div class="records-table-scroll">
                    <table class="records-table">
                        <thead>
                            <tr>
                                <th class="flows-sessions-col-session">${this.t('sessions_modal.col_session')}</th>
                                <th class="flows-sessions-col-flow">${this.t('sessions_modal.col_flow')}</th>
                                <th class="flows-sessions-col-last">${this.t('sessions_modal.col_last')}</th>
                                <th class="flows-sessions-col-actions">${this.t('sessions_modal.col_actions')}</th>
                            </tr>
                        </thead>
                        <tbody>${this._renderRows()}</tbody>
                    </table>
                </div>
            </div>
        `;
    }
}

customElements.define('flows-sessions-modal', FlowsSessionsModal);
registerModalKind(FlowsSessionsModal.modalKind, 'flows-sessions-modal');
