/**
 * WorktrackerActivityThread — comments timeline + inline composer.
 */

import { html, css, nothing, type PropertyValues } from 'lit';
import { ChangedEntries } from '../platform-element/change-highlight.js';
import { changeStyles } from '../styles/shared/records.styles.js';
import { PlatformElement } from '../platform-element/index.js';

import {keyed} from 'lit/directives/keyed.js';
import {workItemScope, workItemAccessScope} from '../base/work-item-lookup.js';
import {sortByInstant} from '../utils/instant.js';
import {isPlatformEventType} from '../events/payload.js';
import type {WorkItemComment} from '../events/wire/worktracker.gen.js';
import { formatPlatformDateTime } from '../utils/format-platform-date.js';
import { buildWorkItemFileCreateSpecJson } from '../utils/file-create-spec.js';
import './platform-icon.js';
import './platform-spinner.js';
import './platform-button.js';
import './platform-empty-state.js';
import './platform-user-chip.js';
import './fields/platform-field.js';
import './platform-file-attachments.js';

export class WorktrackerActivityThread extends PlatformElement {
    static i18nNamespace = 'worktracker';
    declare comments: WorkItemComment[];
    declare commentDraft: string;
    declare commentFiles: unknown[];
    declare workItemId: string;
    declare embedded: boolean;
    declare subtitle: string;
    declare teamOnly: boolean;
    declare busy: boolean;
    declare loading: boolean;
    declare failure: string;


    static override properties = {
        comments: { state:true },
        teamOnly: { type:Boolean, attribute:'team-only' },
        busy: { state:true },
        loading: { state:true },
        failure: { state:true },
        commentDraft: { state:true },
        commentFiles: { state:true },
        workItemId: { type: String, attribute: 'work-item-id' },
        embedded: { type: Boolean },
        /** Подпись под заголовком (например, что Activity — внутренние заметки HITL). */
        subtitle: { type: String },
    };

    static override styles = [
        changeStyles,
        PlatformElement.styles,
        css`
            .wt-activity {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                padding-top: var(--space-4);
                border-top: 1px solid var(--border-subtle);
            }
            .wt-activity-title {
                font-size: var(--text-sm);
                font-weight: var(--font-semibold);
                color: var(--text-secondary);
                margin: 0;
            }
            .wt-activity-subtitle {
                margin: 0;
                font-size: var(--text-xs);
                color: var(--text-secondary);
                line-height: 1.4;
            }
            .wt-comment-list {
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
            }
            .wt-comment-row {
                display: flex;
                gap: var(--space-2);
                align-items: flex-start;
                min-width: 0;
            }
            .wt-comment-body {
                flex: 1;
                min-width: 0;
            }
            .wt-comment-meta {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                margin-bottom: var(--space-1);
            }
            .wt-comment-text[data-remote-change] {
                padding-inline: var(--space-2);
                width: fit-content;
                max-width: 100%;
                box-sizing: border-box;
            }
            .wt-comment-text {
                font-size: var(--text-sm);
                color: var(--text-primary);
                overflow-wrap: anywhere;
                white-space: pre-wrap;
                line-height: 1.5;
            }
            .wt-composer::selection {
                background: var(--selection-bg);
                color: var(--selection-text);
            }
            .wt-composer-send {
                align-self: flex-end;
            }
            .wt-composer-hint {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
            }
            .wt-activity [role=alert] { color:var(--text-secondary); }
            .wt-activity [role=status] { display:flex; justify-content:center; }
            :host {
                display: block;
                min-width: 0;
                height: auto;
            }
            :host([embedded]) .wt-activity {
                padding-top: 0;
                border-top: none;
                margin-top: 0;
                gap: var(--space-2);
            }
            :host([embedded]) .wt-composer-hint {
                margin-top: calc(-1 * var(--space-1));
            }
            .wt-comment-files {
                margin-top: var(--space-2);
            }
            .wt-composer-files {
                margin-top: var(--space-2);
            }
        `,
    ];

    private readonly scope = this.select(state => this.teamOnly ? workItemAccessScope(state) : workItemScope(state));
    private readonly list = this.useOp('worktracker/work_item_comments_list');
    private readonly create = this.useOp('worktracker/work_item_comment');
    private readonly company = this.select(state => state.auth.activeCompanyId);
    private current = '';
    private revision = 0;
    private readonly changes = new ChangedEntries(this);

    constructor() {
        super();
        this.comments = [];
        this.commentDraft = '';
        this.commentFiles = [];
        this.workItemId = '';
        this.embedded = false;
        this.subtitle = '';
        this.teamOnly = this.busy = this.loading = false;
        this.failure = '';
        this.useEvent('worktracker/work_item/comment_created', event => {
            if (isPlatformEventType(event, 'worktracker/work_item/comment_created')
                && this.current === this.identity && this.failure !== 'load'
                && event.payload.work_item_id === this.workItemId && this.accepts(event.payload.comment)) {
                const comment = event.payload.comment;
                const incoming = !this.busy && !this.comments.some(row => row.comment_id === comment.comment_id);
                this.merge([comment]);
                if (incoming && this.comments.at(-1)?.comment_id === comment.comment_id) {
                    this.changes.mark(comment.comment_id);
                }
            }
        });
    }

    private accepts(row: WorkItemComment) {
        return row.work_item_id === this.workItemId && row.company_id === this.company.value;
    }

    private merge(rows: WorkItemComment[]) {
        const byId = new Map(this.comments.map(note => [note.comment_id, note]));
        for (const note of rows) byId.set(note.comment_id, note);
        this.comments = sortByInstant([...byId.values()], note => note.created_at, 'asc');
        this.requestUpdate();
    }

    private get identity() {
        return JSON.stringify([this.scope.value, this.workItemId]);
    }

    override willUpdate(changed: PropertyValues<this>) {
        super.willUpdate(changed);
        if (this.current === this.identity) return;
        this.current = this.identity;
        this.changes.clear();
        this.comments = [];
        this.commentDraft = '';
        this.commentFiles = [];
        this.busy = false;
        this.failure = '';
        if (this.workItemId) void this.reload();
    }

    protected override updated(changed: PropertyValues<this>) {
        super.updated(changed);
        this.changes.revealOnce(id => this.renderRoot.querySelector<HTMLElement>(`[data-comment-id="${CSS.escape(id)}"]`));
    }

    override disconnectedCallback() {
        this.revision++;
        this.current = '';
        super.disconnectedCallback();
    }

    private async reload() {
        if (this.busy || !this.workItemId || this.current !== this.identity) return;
        const revision = ++this.revision;
        const id = this.workItemId;
        this.loading = true;
        this.requestUpdate();
        const result = await this.list.run({work_item_id:id});
        if (!this.isConnected || revision !== this.revision || this.current !== this.identity) return;
        this.loading = false;
        if (!result || !Array.isArray(result.items) || result.items.some(row => !this.accepts(row))) {
            this.comments = [];
            this.failure = 'load';
        } else {
            this.failure = '';
            this.merge(result.items);
        }
        this.requestUpdate();
    }

    private async _submit() {
        const id = this.workItemId;
        const revision = this.revision;
        const text = this.commentDraft.trim();
        if (!id || this.current !== this.identity || !this._canSubmit()) return;
        this.busy = true;
        this.requestUpdate();
        const saved = await this.create.run({work_item_id:id, text, files:this.commentFiles});
        if (!this.isConnected || this.current !== this.identity || revision !== this.revision) return;
        this.busy = false;
        if (!saved || !this.accepts(saved)) {
            this.failure = 'submit';
            this.requestUpdate();
            return;
        }
        this.commentDraft = '';
        this.commentFiles = [];
        this.merge([saved]);
    }

    private _formatTimestamp(value: unknown) {
        if (typeof value !== 'string' || value.length === 0) {
            return '';
        }
        return formatPlatformDateTime(value, this.platformLocale);
    }

    private _onCommentChange(event: CustomEvent<{ value?: unknown }>) {
        const value = event.detail && typeof event.detail.value === 'string' ? event.detail.value : '';
        if (!this.busy) this.commentDraft = value;
    }

    private _onCommentKeydown(event: KeyboardEvent) {
        if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
            event.preventDefault();
            event.stopPropagation();
            if (!this._canSubmit()) return;
            void this._submit();
        }
    }

    private _uploadSpecJson() {
        return buildWorkItemFileCreateSpecJson({ workItemId: this.workItemId });
    }

    private _canSubmit() {
        return !this.failure && !this.busy && !this.loading && (!!this.commentDraft.trim() || this.commentFiles.length > 0);
    }

    private _renderComments() {
        const rows = this.comments;
        if (rows.length === 0) {
            return html`<platform-empty-state icon="chat" .title=${this.t('detail_page.no_comments')}></platform-empty-state>`;
        }
        return html`
            <div class="wt-comment-list">
                ${rows.map((comment) => {
                    const author = comment.author;
                    const userId = author && author.actor_kind === 'user' && typeof author.user_id === 'string'
                        ? author.user_id
                        : '';
                    const createdAt = this._formatTimestamp(comment.created_at);
                    const files = comment.files ?? [];
                    return html`
                        <div class="wt-comment-row">
                            ${userId
                                ? html`<platform-user-chip user-id=${userId} size="sm" .interactive=${false}></platform-user-chip>`
                                : nothing}
                            <div class="wt-comment-body">
                                ${createdAt ? html`<div class="wt-comment-meta">${createdAt}</div>` : nothing}
                                <div class="wt-comment-text"
                                    data-comment-id=${comment.comment_id}
                                    ?data-remote-change=${this.changes.has(comment.comment_id)}
                                >${comment.text}</div>
                                ${files.length > 0 ? html`
                                    <div class="wt-comment-files">
                                        <platform-file-attachments
                                            readonly
                                            .files=${files}
                                            open-source="worktracker_comment_files"
                                        ></platform-file-attachments>
                                    </div>
                                ` : nothing}
                            </div>
                        </div>
                    `;
                })}
            </div>
        `;
    }

    override render() {
        const canSubmit = this._canSubmit();
        const hint = this.teamOnly ? this.t('detail_page.team_private') : this.subtitle;
        const submitLabel = this.t(this.teamOnly ? 'detail_page.save_note' : 'detail_panel.add_comment');
        return keyed(this.current, html`
            <section class="wt-activity">
                <h3 class="wt-activity-title">${this.t(this.teamOnly ? 'detail_page.team_notes' : 'detail_page.section_activity')}</h3>
                ${hint
                    ? html`<p class="wt-activity-subtitle">${hint}</p>`
                    : nothing}
                ${this.loading && !this.comments.length ? html`<div role="status"><platform-spinner></platform-spinner></div>`
                    : this.failure === 'load' ? nothing : this._renderComments()}
                ${this.failure ? html`<div role="alert">
                    ${this.t(this.failure === 'load' ? 'detail_page.comments_failed' : 'detail_page.comment_failed')}
                    <platform-button variant="ghost" ?disabled=${this.loading}
                        @click=${this.reload}>${this.t('detail_page.reload_comments')}</platform-button>
                </div>` : nothing}
                <platform-field
                    class="wt-composer"
                    type="text"
                    mode="edit"
                    data-canon="composer"
                    aria-label=${this.t('detail_panel.label_comment')}
                    .placeholder=${this.t(this.teamOnly ? 'detail_page.note_placeholder' : 'detail_page.comment_placeholder')}
                    ?disabled=${this.busy}
                    .value=${this.commentDraft}
                    @change=${this._onCommentChange}
                    @keydown=${this._onCommentKeydown}
                >
                    <button
                        slot="suffix"
                        type="button"
                        class="btn-icon primary wt-composer-send"
                        ?disabled=${!canSubmit}
                        aria-label=${submitLabel} title=${submitLabel}
                        @click=${this._submit}
                    >
                        <platform-icon name=${this.teamOnly ? 'check' : 'send'} size="18"></platform-icon>
                    </button>
                </platform-field>
                <div class="wt-composer-files">
                    <platform-file-attachments
                        compact
                        ?readonly=${this.busy}
                        .files=${this.commentFiles}
                        .uploadSpec=${this._uploadSpecJson()}
                        open-source="worktracker_comment_composer"
                        @files-change=${(e: CustomEvent<{ files?: unknown }>) => {
                            const files = e.detail && Array.isArray(e.detail.files) ? e.detail.files : [];
                            if (!this.busy) this.commentFiles = files;
                        }}
                    ></platform-file-attachments>
                </div>
                <div class="wt-composer-hint">${this.t('detail_page.comment_hint')}</div>
            </section>
        `);
    }
}

customElements.define('worktracker-activity-thread', WorktrackerActivityThread);
