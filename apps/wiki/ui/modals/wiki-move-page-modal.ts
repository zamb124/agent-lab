/**
 * Перемещение страницы: смена родителя и, при необходимости, пространства.
 *
 * Оба перемещения делаются одним окном, но разными операциями сервера:
 * внутри пространства меняется только родитель, а перенос между
 * пространствами затрагивает ещё и права с индексом поиска.
 */

import { html, css, nothing } from 'lit';
import { PlatformModal } from '@platform/lib/components/glass-modal.js';
import type { OpController, ResourceController } from '@platform/lib/base/use-resource.js';
import type { ResourceItem } from '@platform/lib/events/factories/resource-collection.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';

function missingAsEmpty(value: unknown): string {
    if (value === undefined || value === null) return '';
    return String(value);
}


export class WikiMovePageModal extends PlatformModal {
    static modalKind = 'wiki.move_page';
    static i18nNamespace = 'wiki';

    declare pageId: string;
    declare _namespace: string;
    declare _parentPageId: string;
    private _pages: ResourceController;
    private _namespaces: ResourceController;
    private _move: OpController;
    private _moveNamespace: OpController;

    static override get properties() {
        return {
            ...PlatformModal.properties,
            pageId: { type: String, attribute: 'page-id' },
            _namespace: { state: true },
            _parentPageId: { state: true },
        };
    }

    static override styles = [
        PlatformModal.styles,
        css`
            .form-grid {
                display: grid;
                gap: var(--space-4);
            }

            .move-error {
                display: flex;
                align-items: flex-start;
                gap: var(--space-2);
                padding: var(--space-2) var(--space-3);
                border-radius: var(--radius-md);
                background: color-mix(in srgb, var(--error) 14%, transparent);
                color: var(--error);
                font-size: var(--text-sm);
                line-height: 1.35;
            }
        `,
    ];

    constructor() {
        super();
        this.size = 'sm';
        this.pageId = '';
        this._namespace = '';
        this._parentPageId = '';
        this._pages = this.useResource('wiki/pages');
        this._namespaces = this.useResource('wiki/namespaces');
        this._move = this.useOp('wiki/page_move');
        this._moveNamespace = this.useOp('wiki/page_move_namespace');
    }

    override connectedCallback() {
        super.connectedCallback();
        const page = this._pages.byId[this.pageId];
        if (page) {
            this._namespace = missingAsEmpty(page.namespace);
            this._parentPageId = page.parent_page_id === null ? '' : missingAsEmpty(page.parent_page_id);
        }
    }

    private _namespaceConfig(): { values: { value: string; label: string }[] } {
        return { values: this._namespaces.items.map((item: ResourceItem) => ({ value: missingAsEmpty(item.name), label: missingAsEmpty(item.name) })) };
    }

    /** Родителем не может быть ни сама страница, ни её потомок. */
    private _parentConfig(): { values: { value: string; label: unknown }[] } {
        const values: { value: string; label: unknown }[] = [{ value: '', label: this.t('move.parent_root') }];
        const forbidden = this._descendantIds();
        for (const page of this._pages.items) {
            const id = missingAsEmpty(page.wiki_page_id);
            if (forbidden.has(id)) {
                continue;
            }
            values.push({
                value: id,
                label: page.title === '' ? this.t('page.untitled') : page.title,
            });
        }
        return { values };
    }

    private _descendantIds(): Set<string> {
        const blocked = new Set<string>([this.pageId]);
        let grew = true;
        while (grew) {
            grew = false;
            for (const page of this._pages.items) {
                const id = missingAsEmpty(page.wiki_page_id);
                const parent = missingAsEmpty(page.parent_page_id);
                if (page.parent_page_id !== null
                    && blocked.has(parent)
                    && !blocked.has(id)) {
                    blocked.add(id);
                    grew = true;
                }
            }
        }
        return blocked;
    }

    private _moveFailure(op: OpController): string | null {
        if (op.busy) return null;
        const message = op === this._move ? this._move.error : this._moveNamespace.error;
        if (message === null) return null;
        const request = op.state.lastRequest;
        if (request === null || !isPlainRecord(request.payload) || request.payload.wiki_page_id !== this.pageId) {
            return null;
        }
        if (message.length === 0) {
            throw new Error('wiki-move-page-modal: move failure message required');
        }
        return message;
    }

    private async _submit(): Promise<void> {
        const page = this._pages.byId[this.pageId];
        const parentPageId = this._parentPageId === '' ? null : this._parentPageId;
        const changingNamespace = page !== undefined && this._namespace !== missingAsEmpty(page.namespace);
        const moved = changingNamespace
            ? await this._moveNamespace.run({
                wiki_page_id: this.pageId,
                target_namespace: this._namespace,
                parent_page_id: parentPageId,
            })
            : await this._move.run({
                wiki_page_id: this.pageId,
                parent_page_id: parentPageId,
                position: 0,
            });
        if (moved === null) {
            const failure = this._moveFailure(changingNamespace ? this._moveNamespace : this._move);
            if (failure === null) {
                throw new Error('wiki-move-page-modal: move failure message required');
            }
            return;
        }
        await this._pages.load();
        void this.close();
    }

    override renderHeader() {
        return this.t('move.title');
    }

    override renderBody() {
        const failure = this._moveFailure(this._move) ?? this._moveFailure(this._moveNamespace);
        return html`
            <div class="form-grid">
                ${failure !== null
                    ? html`<div class="move-error" role="alert"><platform-icon name="alert-circle" size="16"></platform-icon><span>${failure}</span></div>`
                    : nothing}
                <platform-field
                    type="enum"
                    mode="edit"
                    label=${this.t('move.namespace_label')}
                    .value=${this._namespace}
                    .config=${this._namespaceConfig()}
                    @change=${(event: CustomEvent<{ value?: unknown }>) => { this._namespace = missingAsEmpty(event.detail.value); }}
                ></platform-field>
                <platform-field
                    type="enum"
                    mode="edit"
                    label=${this.t('move.parent_label')}
                    .value=${this._parentPageId}
                    .config=${this._parentConfig()}
                    @change=${(event: CustomEvent<{ value?: unknown }>) => { this._parentPageId = missingAsEmpty(event.detail.value); }}
                ></platform-field>
            </div>
        `;
    }

    override renderFooter() {
        const moving = this._move.busy || this._moveNamespace.busy;
        return html`
            <platform-button
                variant="primary"
                data-wiki-move-submit
                .loading=${moving}
                ?disabled=${moving}
                @click=${() => this._submit()}
            >
                ${moving ? this.t('move.submitting') : this.t('move.submit')}
            </platform-button>
        `;
    }
}

customElements.define('wiki-move-page-modal', WikiMovePageModal);
registerModalKind(WikiMovePageModal.modalKind, 'wiki-move-page-modal');
