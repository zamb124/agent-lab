import {css, html, nothing} from 'lit';
import {repeat} from 'lit/directives/repeat.js';
import type {PlatformPage} from '@platform/lib/base/PlatformPage.js';
import {isPlatformEventType} from '@platform/lib/events/payload.js';
import type {QuestionResults, SupportSearchPayload} from '@platform/lib/events/wire/sync.gen.js';
import {formatPlatformDateTime} from '@platform/lib/utils/format-platform-date.js';
import type {supportIdentity} from './sync-id-resolvers.js';
import '@platform/lib/components/platform-modal-search-field.js';

export const questionSearchStyles = css`
        .find { display: flex; align-items: center; gap: var(--space-2); margin-block: var(--space-3); }
        .find platform-modal-search-field { flex: 1; min-width: 0; }
        .scope, .match small { color: var(--text-secondary); font-size: var(--text-sm); }
        .match { display: grid; gap: var(--space-2); overflow-wrap: anywhere; }
        .match h2 { margin: 0; }
        .match p { margin: 0; white-space: pre-wrap; }
        .match .actions { justify-content: space-between; margin: 0; }
`;

/** Customer and desk share one search operation, page boundary and result renderer. */
export class SupportQuestionSearch {
    private readonly operation;
    private readonly locale;
    private readonly pageSize = 30;
    private searchTimer = 0;
    private queryVersion = 0;
    private failed = false;
    scope: SupportSearchPayload['scope'] = 'desk';
    query = '';
    matchOffset = 0;
    searchPage: QuestionResults | null = null;

    constructor(
        private readonly host: PlatformPage,
        private readonly identity: (channel: string) => ReturnType<typeof supportIdentity>,
        private readonly openQuestion: (channel: string, message: string) => void,
    ) {
        this.operation = host.useOp('sync/support_search');
        this.locale = host.select(state => state.i18n.locale);
        for (const type of ['sync/message/updated', 'sync/message/deleted', 'sync/message/support_changed']) {
            host.useEvent(type, event => {
                if (!isPlatformEventType(event, 'sync/message/updated')
                    && !isPlatformEventType(event, 'sync/message/deleted')
                    && !isPlatformEventType(event, 'sync/message/support_changed')) return;
                const {channel_id, message_id} = event.payload;
                if (this.searchPage?.items.some(row => row.channel_id === channel_id && row.root_message_id === message_id)) {
                    this.find(this.query, this.matchOffset);
                }
            });
        }
    }

    reset() {
        this.queryVersion++;
        window.clearTimeout(this.searchTimer);
        this.query = '';
        this.searchPage = null;
        this.matchOffset = 0;
    }

    private get description() {
        return this.scope === 'desk' ? 'support.search_scope'
            : this.scope === 'mine' ? 'support.mine_scope' : 'support.company_scope';
    }

    field() {
        return html`<div class="find">
                <platform-modal-search-field layout="fill" .value=${this.query} .placeholder=${this.host.t(this.scope === 'desk' ? 'support.question_search' : 'support.customer_search')}
                    .accessibleName=${this.host.t(this.description)}
                    @change=${(event: CustomEvent<{value: string}>) => this.find(event.detail.value)}></platform-modal-search-field>
                ${this.query ? html`<platform-button variant="ghost" icon="x" icon-only class="clear-search"
                    aria-label=${this.host.t('support.clear_search')} title=${this.host.t('support.clear_search')}
                    @click=${() => this.find('')}></platform-button>` : nothing}
            </div>`;
    }

    find(query: string, offset = 0, scope = this.scope) {
        this.failed = false;
        this.scope = scope;
        this.query = query;
        this.matchOffset = offset;
        this.searchPage = null;
        const version = ++this.queryVersion;
        window.clearTimeout(this.searchTimer);
        const text = query.trim();
        if ((scope !== 'desk' || text) && text.length <= 160) {
            this.searchTimer = window.setTimeout(async () => {
                if (!this.host.isConnected || version !== this.queryVersion) return;
                const page = await this.operation.run({scope, text, offset, limit: this.pageSize});
                if (version !== this.queryVersion || !this.host.isConnected) return;
                if (page && offset && !page.items.length) {
                    this.find(query, offset - this.pageSize);
                    return;
                }
                this.failed = !page;
                this.searchPage = page;
                this.host.requestUpdate();
            }, text ? 240 : 0);
        }
        this.host.requestUpdate();
    }

    results(reloadChannels: () => void) {
        const page = this.searchPage;
        return html`<div class="actions">
            <span class="scope">${this.host.t(this.description)}</span>
            ${page && (page.has_more || this.matchOffset) ? html`
                <platform-button variant="ghost" ?disabled=${!this.matchOffset}
                    @click=${() => this.find(this.query, this.matchOffset - this.pageSize)}>${this.host.t('support.previous')}</platform-button>
                <span>${this.matchOffset + 1}–${this.matchOffset + page.items.length}</span>
                <platform-button class="more" variant="ghost" ?disabled=${!page.has_more}
                    @click=${() => this.find(this.query, this.matchOffset + this.pageSize)}>${this.host.t('support.next')}</platform-button>` : nothing}
        </div>
        ${this.query.trim().length > 160 ? html`<p role="alert">${this.host.t('support.query_limit')}</p>`
        : !page && this.failed ? html`<p role="alert">${this.host.t('support.search_error')}</p>
            <platform-button @click=${() => this.find(this.query, this.matchOffset)}>${this.host.t('support.retry')}</platform-button>`
        : !page ? html`<platform-spinner></platform-spinner>` : !page.items.length ? html`<p role="status">${this.host.t('support.no_matches')}</p>`
        : repeat(page.items, row => row.root_message_id, row => {
            const company = this.identity(row.channel_id);
            if (!company) return html`<p role="status">${this.host.t('support.unavailable')}
                <platform-button variant="ghost" @click=${() => {
                    reloadChannels();
                    this.find(this.query, this.matchOffset);
                }}>${this.host.t('support.retry')}</platform-button></p>`;
            return html`<article class="match" data-message=${row.root_message_id}>
                <h2><span class="audience">${this.host.t(company.requester ? 'support.private' : 'support.open_shared')}</span>
                    <bdi>${company.title}</bdi></h2>
                <small>#${row.root_message_id.slice(0,8)} · ${formatPlatformDateTime(row.created_at, this.locale.value)}</small>
                <p>${row.preview ?? this.host.t('support.open_question')}</p>
                <div class="actions"><span>${this.host.t(row.support_state ? 'support.status_' + row.support_state : 'support.status_sent')}</span>
                    <platform-button class="reply" @click=${() => this.openQuestion(row.channel_id, row.root_message_id)}>${this.host.t('support.replies')}</platform-button>
                </div>
            </article>`;
        })}`;
    }
}
