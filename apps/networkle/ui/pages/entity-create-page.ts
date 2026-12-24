/**
 * NetworkleEntityCreatePage — страница создания сущности.
 *
 * Команды страницы находятся в слоте actions компонента page-header.
 * Состояние кнопок синхронизируется через DOM-событие networkle-entity-card-toolbar-state,
 * которое карточка эмитит в updated().
 */

import { nothing, html, css } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-button.js';
import { NetworkleEntityCard } from '../components/entity-card.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type {
    CSSResultGroup,
    PropertyDeclarations,
    TemplateResult,
} from 'lit';

export class NetworkleEntityCreatePage extends PlatformPage {
    static i18nNamespace = 'networkle';

    static override properties: PropertyDeclarations = {
        _pickingType: { state: true },
        _saveDisabled: { state: true },
        _submitting: { state: true },
    };
    declare _pickingType: boolean;
    declare _saveDisabled: boolean;
    declare _submitting: boolean;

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
            .create-shell {
                display: flex;
                flex-direction: column;
                flex: 1 1 0%;
                min-height: 0;
                width: 100%;
                overflow: hidden;
            }
            .header-wrap {
                flex-shrink: 0;
                padding: 0;
            }
            .body {
                flex: 1;
                min-height: 0;
                overflow: hidden;
                display: flex;
            }
            .body networkle-entity-card {
                flex: 1;
                width: 100%;
                min-height: 0;
            }
        `,
    ];

    constructor() {
        super();
        this._pickingType = true;
        this._saveDisabled = true;
        this._submitting = false;
    }

    override connectedCallback(): void {
        super.connectedCallback();
        if (this.shadowRoot) {
            this.useDomEvent(this.shadowRoot, 'networkle-entity-card-toolbar-state', (e) => this._onCardToolbarState(e));
        }
    }

    _onCardToolbarState(ev: Event) {
        if (!(ev instanceof CustomEvent) || !isPlainRecord(ev.detail)) {
            throw new Error('networkle-entity-card-toolbar-state: invalid detail');
        }
        const saveDisabled = ev.detail.saveDisabled;
        const submitting = ev.detail.submitting;
        if (typeof saveDisabled !== 'boolean' || typeof submitting !== 'boolean') {
            throw new Error('networkle-entity-card-toolbar-state: invalid detail');
        }
        this._pickingType = ev.detail.pickingType === true;
        this._saveDisabled = saveDisabled;
        this._submitting = submitting;
    }

    _getCard(): NetworkleEntityCard {
        const root = this.shadowRoot;
        if (root === null) {
            throw new Error('NetworkleEntityCreatePage: networkle-entity-card missing');
        }
        const card = root.querySelector('networkle-entity-card');
        if (!(card instanceof NetworkleEntityCard)) {
            throw new Error('NetworkleEntityCreatePage: networkle-entity-card missing');
        }
        return card;
    }

    _onToolbarSave() {
        this._getCard().triggerSave();
    }

    _onToolbarCancel() {
        this._getCard().triggerCreateCancel();
    }

    override render(): TemplateResult {
        return html`
            <div class="create-shell">
                <div class="header-wrap">
                    <page-header breadcrumb-label=${this.t('routes.entity_new')} title=${this.t('entity_detail_page.create_title')}>
                        ${this._pickingType ? nothing : html`
                            <platform-button slot="actions" variant="primary" icon="check"
                                ?disabled=${this._saveDisabled} ?loading=${this._submitting}
                                aria-label=${this._submitting ? this.t('entity_modal.action_saving') : this.t('entity_modal.action_create')}
                                @click=${this._onToolbarSave}
                            ></platform-button>
                        `}
                        <platform-button slot="actions" variant="ghost" icon="close"
                            aria-label=${this.t('entity_modal.action_cancel')} @click=${this._onToolbarCancel}
                        ></platform-button>
                    </page-header>
                </div>
                <div class="body">
                    <networkle-entity-card
                        surface="page"
                        panel-mode="create"
                        @entity-created=${this._onEntityCreated}
                        @create-cancelled=${() => this.navigate('entities')}
                    ></networkle-entity-card>
                </div>
            </div>
        `;
    }

    _onEntityCreated(event: CustomEvent) {
        const d = event.detail;
        if (!d || typeof d.entity_id !== 'string') {
            throw new Error('entity-created: entity_id required');
        }
        this.navigate('entity', { itemId: d.entity_id });
    }
}

customElements.define('networkle-entity-create-page', NetworkleEntityCreatePage);
