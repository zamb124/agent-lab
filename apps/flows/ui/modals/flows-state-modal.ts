/**
 * flows-state-modal — viewer для state сессии.
 *
 * useOp('flows/session_state') по props.sessionId. Отображает state в JSON-эдиторе.
 */

import { renderLoadError } from '@platform/lib/components/platform-empty-state.js';
import type { OpController } from '@platform/lib/base/use-resource.js';
import { html, css } from 'lit';
import { PlatformModal } from '@platform/lib/components/glass-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import '../components/editors/flows-code-editor.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues} from 'lit';

export class FlowsStateModal extends PlatformModal {
    static modalKind = 'flows.state';
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        ...PlatformModal.properties,
        sessionId: { type: String },
    };
    declare sessionId: string;

    static override styles: CSSResultGroup = [
        PlatformModal.styles,
        css`
            :host .modal.full .modal-content,
            :host .modal.fullscreen .modal-content {
                display: flex;
                flex-direction: column;
                min-height: 0;
            }
            /* Цепочка flex + fill-parent: иначе CM растягивается по документу, :host режет overflow:hidden без скролла. */
            .state-modal-editor-wrap {
                flex: 1 1 auto;
                display: flex;
                flex-direction: column;
                min-height: 0;
                max-height: 100%;
            }
            flows-code-editor[fill-parent] {
                min-height: 0;
            }
        `,
    ];
    private _stateOp: OpController;

    constructor() {
        super();
        this.size = 'full';
        this.sessionId = '';
        this._stateOp = this.useOp('flows/session_state');
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (changed.has('sessionId') && this.sessionId) {
            this._loadState();
        }
    }

    private _loadState() {
        void this._stateOp.run({ session_id: this.sessionId });
    }

    override renderHeader() {
        return this.t('state_modal.modal_title');
    }

    override renderBody() {
        const result = this._stateOp.lastResult;
        if (this._stateOp.busy) return html`<platform-empty-state loading></platform-empty-state>`;
        if (this._stateOp.error) return renderLoadError(this.t('state_modal.load_failed'), this.t('flows_sidebar.retry'), this._loadState);
        if (!this.sessionId || result === null) return html`<platform-empty-state icon="info" title=${this.t('state_modal.empty')}></platform-empty-state>`;
        const json = JSON.stringify(result, null, 2);
        return html`
            <div class="state-modal-editor-wrap">
                <flows-code-editor
                    language="json"
                    readonly
                    fill-parent
                    .value=${json}
                ></flows-code-editor>
            </div>
        `;
    }
}

customElements.define('flows-state-modal', FlowsStateModal);
registerModalKind(FlowsStateModal.modalKind, 'flows-state-modal');
