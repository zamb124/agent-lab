/**
 * История версий страницы: список ревизий и сравнение с текущим текстом.
 *
 * Дифф считается по строкам markdown, а не по узлам ProseMirror: markdown
 * читаем человеком, и именно его сравнивают глазами при откате.
 */

import { html, css, nothing } from 'lit';
import type { PropertyValues } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { OpController } from '@platform/lib/base/use-resource.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';
import { formatPlatformDateTime } from '@platform/lib/utils/format-platform-date.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/platform-empty-state.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-user-chip.js';

export interface WikiLineDiffRow {
    kind: 'same' | 'added' | 'removed';
    text: string;
}

interface WikiRevisionItem {
    wiki_revision_id?: string;
    title?: unknown;
    created_at?: string | number | Date;
    [key: string]: unknown;
}

function isWikiRevisionItem(value: unknown): value is WikiRevisionItem {
    return isPlainRecord(value);
}

function markdownField(value: unknown, key: string): string {
    if (!isPlainRecord(value)) return '';
    const field = value[key];
    return typeof field === 'string' ? field : '';
}

function missingAsEmpty(value: unknown): string {
    if (value === undefined || value === null) return '';
    return String(value);
}


/**
 * Построчный дифф: строки, которых нет во второй версии, помечаются как
 * удалённые, новые — как добавленные. Порядок сохраняется по текущей версии.
 *
 * @param {string} before
 * @param {string} after
 * @returns {{ kind: 'same' | 'added' | 'removed', text: string }[]}
 */
function storedCount(counts: Map<string, number>, line: string): number {
    const current = counts.get(line);
    return current === undefined ? 0 : current;
}

export function buildLineDiff(before: string, after: string): WikiLineDiffRow[] {
    const beforeLines = before.split('\n');
    const afterLines = after.split('\n');
    const beforeCounts = new Map<string, number>();
    for (const line of beforeLines) {
        beforeCounts.set(line, storedCount(beforeCounts, line) + 1);
    }
    const afterCounts = new Map<string, number>();
    for (const line of afterLines) {
        afterCounts.set(line, storedCount(afterCounts, line) + 1);
    }

    const rows: WikiLineDiffRow[] = [];
    for (const line of beforeLines) {
        const inAfter = storedCount(afterCounts, line) > 0;
        if (inAfter) {
            afterCounts.set(line, storedCount(afterCounts, line) - 1);
            rows.push({ kind: 'same', text: line });
        } else {
            rows.push({ kind: 'removed', text: line });
        }
    }
    for (const line of afterLines) {
        if (storedCount(beforeCounts, line) > 0) {
            beforeCounts.set(line, storedCount(beforeCounts, line) - 1);
            continue;
        }
        rows.push({ kind: 'added', text: line });
    }
    return rows.filter((row) => row.text.trim() !== '' || row.kind !== 'same');
}

export class WikiHistoryPage extends PlatformPage {
    static i18nNamespace = 'wiki';

    declare pageId: string;
    declare _selectedRevisionId: string;
    declare _diffRows: WikiLineDiffRow[];
    private _revisions: OpController;
    private _revisionRead: OpController;
    private _revisionRestore: OpController;
    private _markdown: OpController;
    private _locale: SelectController<unknown>;

    static override properties = {
        pageId: { type: String, attribute: 'page-id' },
        _selectedRevisionId: { state: true },
        _diffRows: { state: true },
    };

    static override styles = [
        PlatformPage.styles,
        css`
            :host {
                display: block;
                height: 100%;
                overflow: hidden;
            }

            .layout {
                display: grid;
                grid-template-columns: 22rem minmax(0, 1fr);
                height: 100%;
            }

            .list {
                border-right: 1px solid var(--glass-border-subtle);
                overflow-y: auto;
                padding: var(--space-4) var(--space-3);
            }

            .head {
                display: flex;
                align-items: center;
                justify-content: space-between;
                margin-bottom: var(--space-3);
            }

            .title {
                margin: 0;
                font-size: var(--text-lg);
                font-weight: var(--font-semibold);
                color: var(--text-primary);
            }

            .revision {
                display: block;
                width: 100%;
                padding: var(--space-2) var(--space-3);
                border: 1px solid transparent;
                border-radius: var(--radius-sm);
                background: transparent;
                color: var(--text-secondary);
                font-family: inherit;
                text-align: left;
                cursor: pointer;
            }

            .revision:hover {
                background: var(--wiki-surface-muted);
            }

            .revision.is-selected {
                border-color: var(--wiki-accent);
                background: var(--wiki-accent-soft);
                color: var(--text-primary);
            }

            .revision-title {
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
            }

            .revision-meta {
                color: var(--text-tertiary);
                font-size: var(--text-xs);
            }

            .diff {
                overflow-y: auto;
                padding: var(--space-5);
                font-family: var(--font-mono);
                font-size: var(--text-xs);
                line-height: 1.6;
            }

            .diff-line {
                padding: 1px var(--space-2);
                white-space: pre-wrap;
                overflow-wrap: anywhere;
            }

            .diff-line[data-kind='added'] {
                background: color-mix(in srgb, var(--success) 14%, transparent);
                color: var(--success);
            }

            .diff-line[data-kind='removed'] {
                background: color-mix(in srgb, var(--error) 14%, transparent);
                color: var(--error);
            }

            .restore-error {
                display: flex;
                align-items: flex-start;
                gap: var(--space-2);
                margin: var(--space-3) 0;
                padding: var(--space-2) var(--space-3);
                border-radius: var(--radius-md);
                background: color-mix(in srgb, var(--error) 14%, transparent);
                color: var(--error);
                font-family: var(--font-sans);
                font-size: var(--text-sm);
                line-height: 1.35;
            }

            .state {
                padding: var(--space-8);
                text-align: center;
                color: var(--text-tertiary);
                font-size: var(--text-sm);
            }
        `,
    ];

    constructor() {
        super();
        this.pageId = '';
        this._selectedRevisionId = '';
        this._diffRows = [];
        this._revisions = this.useOp('wiki/revisions');
        this._revisionRead = this.useOp('wiki/revision_read');
        this._revisionRestore = this.useOp('wiki/revision_restore');
        this._markdown = this.useOp('wiki/page_markdown');
        this._locale = this.select((state) => state.i18n.locale);
    }

    override updated(changed: PropertyValues<this>) {
        super.updated(changed);
        if (changed.has('pageId') && this.pageId !== '') {
            void this._revisions.run({ wiki_page_id: this.pageId });
            void this._markdown.run({ wiki_page_id: this.pageId });
        }
    }

    private _revisionItems(): WikiRevisionItem[] {
        const state = this._revisions.lastResult;
        if (state === null) {
            return [];
        }
        if (!isPlainRecord(state)) {
            throw new Error('wiki revisions: lastResult.items required');
        }
        const items = state.items;
        if (!Array.isArray(items)) {
            throw new Error('wiki revisions: lastResult.items required');
        }
        const rows: WikiRevisionItem[] = [];
        for (const item of items) {
            if (!isWikiRevisionItem(item)) {
                throw new Error('wiki revisions: revision must be an object');
            }
            rows.push(item);
        }
        return rows;
    }

    private async _selectRevision(revisionId: string): Promise<void> {
        this._selectedRevisionId = revisionId;
        const revision = await this._revisionRead.run({ wiki_revision_id: revisionId });
        const currentText = markdownField(this._markdown.lastResult, 'markdown');
        const revisionText = markdownField(revision, 'text_markdown');
        this._diffRows = buildLineDiff(revisionText, currentText);
    }

    private _restoreFailure(): string | null {
        if (this._revisionRestore.busy) return null;
        const message = this._revisionRestore.error;
        if (message === null) return null;
        const request = this._revisionRestore.state.lastRequest;
        if (
            request === null
            || !isPlainRecord(request.payload)
            || request.payload.wiki_revision_id !== this._selectedRevisionId
        ) {
            return null;
        }
        if (message.length === 0) {
            throw new Error('wiki-history-page: restore failure message required');
        }
        return message;
    }

    private async _restore(): Promise<void> {
        if (this._selectedRevisionId === '') {
            throw new Error('wiki-history-page: revision id required');
        }
        const confirmed = await platformConfirm(this.t('history.restore_confirm_body'), {
            title: this.t('history.restore_confirm_title'),
            confirmText: this.t('history.restore'),
        });
        if (!confirmed) {
            return;
        }
        const restored = await this._revisionRestore.run({ wiki_revision_id: this._selectedRevisionId });
        if (restored === null) {
            if (this._restoreFailure() === null) {
                throw new Error('wiki-history-page: restore failure message required');
            }
            return;
        }
        this.navigate('wiki_page', { pageId: this.pageId });
    }

    override render() {
        const revisions = this._revisionItems();
        return html`
            <div class="layout">
                <div class="list">
                    <div class="head">
                        <h1 class="title">${this.t('history.title')}</h1>
                        <platform-button
                            variant="ghost"
                            density="compact"
                            data-wiki-history-back
                            @click=${() => this.navigate('wiki_page', { pageId: this.pageId })}
                        >${this.t('history.back_to_page')}</platform-button>
                    </div>
                    ${revisions.length === 0
                        ? html`<platform-empty-state icon="history" title=${this.t('history.empty')}></platform-empty-state>`
                        : revisions.map((revision) => html`
                              <button
                                  class="revision ${revision.wiki_revision_id === this._selectedRevisionId ? 'is-selected' : ''}"
                                  type="button"
                                  data-wiki-revision=${revision.wiki_revision_id}
                                  @click=${() => this._selectRevision(missingAsEmpty(revision.wiki_revision_id))}
                              >
                                  <div class="revision-title">
                                      ${revision.title === '' ? this.t('page.untitled') : revision.title}
                                  </div>
                                  <div class="revision-meta">
                                      ${formatPlatformDateTime(new Date(revision.created_at === undefined || revision.created_at === null ? '' : revision.created_at), missingAsEmpty(this._locale.value))}
                                  </div>
                              </button>
                          `)}
                </div>
                <div class="diff">${this._renderDiff()}</div>
            </div>
        `;
    }

    private _renderDiff() {
        if (this._selectedRevisionId === '') {
            return html`<platform-empty-state icon="history" title=${this.t('history.current')}></platform-empty-state>`;
        }
        if (this._revisionRead.busy) {
            return html`<platform-empty-state loading></platform-empty-state>`;
        }
        const restoring = this._revisionRestore.busy;
        const failure = this._restoreFailure();
        return html`
            <platform-button
                variant="primary"
                density="compact"
                data-wiki-restore
                .loading=${restoring}
                ?disabled=${restoring}
                @click=${() => this._restore()}
            >
                ${restoring ? this.t('history.restoring') : this.t('history.restore')}
            </platform-button>
            ${failure !== null
                ? html`<div class="restore-error" role="alert"><platform-icon name="alert-circle" size="16"></platform-icon><span>${failure}</span></div>`
                : nothing}
            ${this._diffRows.map((row) => html`
                <div class="diff-line" data-kind=${row.kind}>${row.text}</div>
            `)}
        `;
    }
}

customElements.define('wiki-history-page', WikiHistoryPage);
