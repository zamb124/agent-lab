/**
 * CRMAccessRequestsPage — список входящих запросов доступа к сущностям.
 *
 * Маршрут: `/crm/access-requests`. Показывает запросы, где текущий пользователь
 * является owner. Backend публикует ссылки `/crm/access-requests/{access_request_id}` в
 * нотификациях, отсюда entry-point.
 *
 * Источники:
 *   - `useResource('crm/access_requests', { autoload: true })` — list через
 *     listQuery({ status, limit, offset }).
 *   - `useOp('crm/access_request_update')` — PUT /access-requests/{access_request_id}.
 *
 * UI: chips-фильтр (pending / approved / rejected) → список запросов;
 * для pending — кнопки «Одобрить» / «Отклонить».
 *
 * Подписки:
 *   - `crm/access_request_update.SUCCEEDED` → reload текущего фильтра.
 *   - WS `crm/access_request/created` (если backend публикует) → reload.
 */

import { html, css, nothing } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/platform-segmented-control.js';
import '@platform/lib/components/platform-empty-state.js';
import '@platform/lib/components/platform-icon.js';
import { formatPlatformDate } from '@platform/lib/utils/format-platform-date.js';
import type {
    CSSResultGroup,
    PropertyDeclarations,
    TemplateResult,
} from 'lit';
import type {
    OpController,
    ResourceController,
} from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';

const RESOURCE_NAME = 'crm/access_requests';
const UPDATE_OP = 'crm/access_request_update';

const STATUS_PENDING = 'pending';
const STATUS_APPROVED = 'approved';
const STATUS_REJECTED = 'rejected';
const STATUSES = [STATUS_PENDING, STATUS_APPROVED, STATUS_REJECTED];

const DATE_OPTIONS = Object.freeze({
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
});

export class CRMAccessRequestsPage extends PlatformPage {
    static i18nNamespace = 'crm';

    static override properties: PropertyDeclarations = {
        _status: { state: true },
    };
    declare _status: string;

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                width: 100%;
                height: 100%;
                min-height: 0;
                overflow: hidden;
            }

            platform-segmented-control {
                align-self: flex-start;
                margin-bottom: var(--space-3);
            }
            .body {
                flex: 1;
                min-height: 0;
                padding: 0;
                overflow-y: auto;
            }

            .list {
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
                max-width: 880px;
            }

            .request {
                display: grid;
                grid-template-columns: 1fr auto;
                gap: var(--space-3);
                padding: var(--space-4);
                border: 1px solid var(--crm-stroke);
                border-radius: var(--radius-lg);
                background: var(--crm-surface);
            }

            .request-main {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                min-width: 0;
            }
            .request-title {
                margin: 0;
                font-size: var(--text-base);
                font-weight: 600;
                color: var(--text-primary);
            }
            .request-title button {
                background: transparent;
                border: none;
                color: var(--accent);
                cursor: pointer;
                padding: 0;
                font: inherit;
                font-weight: 600;
            }
            .request-title button:hover { text-decoration: underline; }

            .request-meta {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-3);
                color: var(--text-tertiary);
                font-size: var(--text-xs);
            }
            .request-meta span {
                display: inline-flex;
                align-items: center;
                gap: 4px;
            }

            .request-message {
                margin: 0;
                color: var(--text-secondary);
                font-size: var(--text-sm);
                line-height: 1.4;
                white-space: pre-wrap;
                padding: var(--space-2) var(--space-3);
                background: var(--glass-tint-subtle);
                border-radius: var(--radius-md);
            }

            .status-badge {
                display: inline-flex;
                align-items: center;
                padding: 2px 8px;
                font-size: var(--text-xs);
                border-radius: var(--radius-full);
            }
            .status-badge.pending { background: color-mix(in srgb, var(--warning) 15%, transparent); color: var(--warning); }
            .status-badge.approved { background: color-mix(in srgb, var(--success) 15%, transparent); color: var(--success); }
            .status-badge.rejected { background: color-mix(in srgb, var(--error) 15%, transparent); color: var(--error); }

            .request-actions {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                align-items: stretch;
            }
            .btn-approve {
                background: color-mix(in srgb, var(--success) 10%, transparent);
                border-color: color-mix(in srgb, var(--success) 40%, transparent);
                color: var(--success);
            }
            .btn-approve:hover:not(:disabled) {
                background: var(--success);
                color: var(--text-on-accent);
                border-color: var(--success);
            }
            .btn-reject {
                background: color-mix(in srgb, var(--error) 10%, transparent);
                border-color: color-mix(in srgb, var(--error) 40%, transparent);
                color: var(--error);
            }
            .btn-reject:hover:not(:disabled) {
                background: var(--error);
                color: var(--text-on-accent);
                border-color: var(--error);
            }
        `,
    ];

    private _requests: ResourceController;
    private _updateOp: OpController;
    private _locale: SelectController<string>;

    constructor() {
        super();
        this._status = STATUS_PENDING;
        this._requests = this.useResource(RESOURCE_NAME);
        this._updateOp = this.useOp(UPDATE_OP);
        this._locale = this.select((s) => typeof s.i18n.locale === 'string' && s.i18n.locale.length > 0 ? s.i18n.locale : 'en');
    }

    _formatDate(value: unknown): string {
        if (typeof value !== 'string' || value.length === 0) {
            return '';
        }
        const d = new Date(value);
        if (Number.isNaN(d.getTime())) {
            return value;
        }
        return formatPlatformDate(d, this._locale.value ?? 'en', DATE_OPTIONS);
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this._reload();
    }

    _reload() {
        this._requests.load({ status: this._status, limit: 100, offset: 0 });
    }

    _onPickStatus(status: string) {
        if (STATUSES.indexOf(status) === -1) return;
        this._status = status;
        this._reload();
    }

    _onApprove(accessRequestId: string) {
        this._updateOp.run({
            access_request_id: accessRequestId,
            status: STATUS_APPROVED,
        });
    }

    _onReject(accessRequestId: string) {
        this._updateOp.run({
            access_request_id: accessRequestId,
            status: STATUS_REJECTED,
        });
    }

    _onOpenEntity(entityId: unknown) {
        if (typeof entityId !== 'string' || entityId.length === 0) return;
        this.navigate('entity', { itemId: entityId });
    }

    override render(): TemplateResult {
        const items = this._requests.items;
        const loading = this._requests.loading;
        const updating = this._updateOp.busy;

        return html`
            <page-header .title=${this.t('access_requests_page.title')}
                .subtitle=${this.t('access_requests_page.subtitle')}></page-header>
            <platform-segmented-control
                .value=${this._status}
                .items=${STATUSES.map(status => ({ value: status, label: this.t(`access_requests_page.filter_${status}`) }))}
                @change=${(event: CustomEvent<{ value: string }>) => this._onPickStatus(event.detail.value)}
            ></platform-segmented-control>
            <div class="body">
                ${loading && items.length === 0
                    ? html`<platform-empty-state loading></platform-empty-state>`
                    : items.length === 0
                        ? html`
                            <platform-empty-state icon="lock"
                                title=${this.t(`access_requests_page.empty_${this._status}`)}
                            ></platform-empty-state>
                        `
                        : html`
                            <div class="list">
                                ${items.map((req) => this._renderRequest(req, updating))}
                            </div>
                        `}
            </div>
        `;
    }

    _renderRequest(req: Record<string, unknown>, updating: boolean): TemplateResult {
        const resourceTitle = typeof req.resource_title === 'string' && req.resource_title.length > 0
            ? req.resource_title
            : req.resource_id;
        const requesterName = typeof req.requester_name === 'string' && req.requester_name.length > 0
            ? req.requester_name
            : req.requester_id;
        const isPending = req.status === STATUS_PENDING;
        const message = typeof req.message === 'string' && req.message.length > 0 ? req.message : '';
        const accessRequestId = typeof req.access_request_id === 'string' ? req.access_request_id : '';

        return html`
            <article class="request">
                <div class="request-main">
                    <h3 class="request-title">
                        ${this.t('access_requests_page.requester_label')}
                        ${requesterName}
                        ${this.t('access_requests_page.requests_access_to')}
                        <button type="button" @click=${() => this._onOpenEntity(req.resource_id)}>
                            ${resourceTitle}
                        </button>
                    </h3>
                    <div class="request-meta">
                        <span>
                            <platform-icon name="calendar" size="11"></platform-icon>
                            ${this._formatDate(req.created_at)}
                        </span>
                        <span class="status-badge ${req.status}">
                            ${this.t(`access_requests_page.status_${req.status}`)}
                        </span>
                    </div>
                    ${message.length > 0
                        ? html`<p class="request-message">${message}</p>`
                        : nothing}
                </div>
                ${isPending ? html`
                    <div class="request-actions">
                        <button
                            type="button"
                            class="btn btn-approve"
                            ?disabled=${updating}
                            @click=${() => this._onApprove(accessRequestId)}
                        >
                            <platform-icon name="check" size="14"></platform-icon>
                            ${this.t('access_requests_page.action_approve')}
                        </button>
                        <button
                            type="button"
                            class="btn btn-reject"
                            ?disabled=${updating}
                            @click=${() => this._onReject(accessRequestId)}
                        >
                            <platform-icon name="close" size="14"></platform-icon>
                            ${this.t('access_requests_page.action_reject')}
                        </button>
                    </div>
                ` : nothing}
            </article>
        `;
    }
}

customElements.define('crm-access-requests-page', CRMAccessRequestsPage);
