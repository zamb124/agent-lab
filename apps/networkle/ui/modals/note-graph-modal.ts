/**
 * NetworkleNoteGraphModal — мини-граф связей вокруг конкретной заметки.
 *
 * Свойства:
 *   - noteId: string — обязательный, id заметки.
 *
 * Поток:
 *   1. На open `entitiesResource.get(noteId)` подгружает имя заметки в шапку.
 *   2. Тело — `<networkle-mini-graph viewMode="3d" .entityId=${noteId}>`.
 *   3. Клик по сущности в графе — `entity-open` событие → close модалку и
 *      переход к записи по её типу.
 */

import { recordRoute } from '../_helpers/entity-type-ids.js';
import { entityTitle } from '../styles/networkle-shared.styles.js';
import { html, css } from 'lit';
import { PlatformModal } from '@platform/lib/components/glass-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-spinner.js';
import '../components/networkle-mini-graph.js';
import type {
    CSSResultGroup,
    PropertyDeclarations,
} from 'lit';
import type {
    ResourceController,
} from '@platform/lib/base/use-resource.js';

const ENTITIES_NAME = 'networkle/entities';

export class NetworkleNoteGraphModal extends PlatformModal {
    static modalKind = 'networkle.note_graph';
    static i18nNamespace = 'networkle';

    static override properties: PropertyDeclarations = {
        ...PlatformModal.properties,
        noteId: { type: String },
    };
    declare noteId: string;

    static override styles: CSSResultGroup = [
        ...(PlatformModal.styles ? [PlatformModal.styles] : []),
        css`
            .body {
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
                min-height: 480px;
                height: 60vh;
            }
            .head {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                padding: var(--space-2) 0;
                color: var(--text-tertiary);
                font-size: var(--text-sm);
            }
            .head .name { ${entityTitle} }
            .graph-wrap {
                flex: 1;
                min-height: 0;
                display: flex;
            }
            networkle-mini-graph {
                flex: 1;
                min-height: 0;
            }
            .footer-actions {
                display: flex;
                justify-content: flex-end;
                width: 100%;
            }
        `,
    ];

    private _entities: ResourceController;

    constructor() {
        super();
        this.size = 'lg';
        this.noteId = '';
        this._entities = this.useResource(ENTITIES_NAME);
    }

    override connectedCallback(): void {
        super.connectedCallback();
        if (typeof this.noteId !== 'string' || this.noteId.length === 0) {
            throw new Error('NetworkleNoteGraphModal: prop "noteId" required');
        }
        this._entities.get(this.noteId);
    }

    _note() {
        const item = this._entities.byId[this.noteId];
        return item === undefined ? null : item;
    }

    _onEntityOpen(event: CustomEvent) {
        const entityId = event.detail && event.detail.entityId ? event.detail.entityId : '';
        if (typeof entityId !== 'string' || entityId.length === 0) return;
        if (entityId === this.noteId) return;
        this.close();
        this.navigate(recordRoute(event.detail.entity_type), { itemId: entityId });
    }

    override renderHeader() {
        return this.t('note_graph_modal.header');
    }

    override renderBody() {
        const note = this._note();
        const name = note !== null && typeof note.name === 'string' && note.name.length > 0
            ? note.name
            : this.noteId;
        const noteNs =
            note !== null && typeof note.namespace === 'string' && note.namespace.length > 0
                ? note.namespace
                : '';
        return html`
            <div class="body">
                <div class="head">
                    <platform-icon name="git-branch" size="14"></platform-icon>
                    <span>${this.t('note_graph_modal.subtitle')}</span>
                    <span class="name">${name}</span>
                </div>
                <div class="graph-wrap">
                    <networkle-mini-graph
                        fill-container
                        viewMode="3d"
                        .entityId=${this.noteId}
                        namespace=${noteNs}
                        @entity-open=${this._onEntityOpen}
                    ></networkle-mini-graph>
                </div>
            </div>
        `;
    }

    override renderFooter() {
        return html`
            <div class="footer-actions">
                <button type="button" class="btn btn-secondary" @click=${() => this.close()}>
                    ${this.t('note_graph_modal.close')}
                </button>
            </div>
        `;
    }
}

customElements.define('networkle-note-graph-modal', NetworkleNoteGraphModal);
registerModalKind(NetworkleNoteGraphModal.modalKind, 'networkle-note-graph-modal');
