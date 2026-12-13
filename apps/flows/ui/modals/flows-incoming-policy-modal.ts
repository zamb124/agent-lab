/**
 * flows-incoming-policy-modal — выбор incoming_policy ноды (any | all).
 *
 * Тело — две карточки: ANY (нода стартует при первом пришедшем ребре) и
 * ALL (AND-слияние, нода ждёт завершения всех входящих). Клик по карточке
 * сразу пишет политику в `flows/editor.skillsData.nodes[nodeId]` и
 * закрывает модалку. Кнопок Save/Cancel нет.
 */

import type { OpController, ControllerFor } from '@platform/lib/base/use-resource.js';
import { html, css } from 'lit';
import { PlatformModal } from '@platform/lib/components/glass-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import { pickerGridStyles } from '@platform/lib/components/platform-picker-card.js';
import { asObject, isPlainObject } from '../_helpers/flows-resolvers.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues} from 'lit';

export class FlowsIncomingPolicyModal extends PlatformModal {
    static modalKind = 'flows.incoming_policy';
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        ...PlatformModal.properties,
        nodeId: { type: String },
        _policy: { state: true },
        _hydrated: { state: true },
    }
    declare nodeId: string;
    declare _policy: string;
    declare _hydrated: boolean;

    static override styles: CSSResultGroup = [
        PlatformModal.styles,
        pickerGridStyles,
        css`
            .subtitle {
                margin: 0 0 var(--space-4);
                font-size: var(--text-sm);
                color: var(--text-secondary);
                line-height: 1.4;
            }
            .subtitle-id {
                font-family: var(--font-mono);
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                display: block;
                margin-top: var(--space-1);
            }
        `,
    ];
    private _editor: ControllerFor<'flows/editor'>;

    constructor() {
        super();
        this.size = 'lg';
        this.nodeId = '';
        this._policy = 'any';
        this._hydrated = false;
        this._editor = this.useOp('flows/editor');
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (changed.has('nodeId') || (changed.has('open') && this.open)) {
            this._hydrated = false;
        }
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated?.(changed);
        if (!this._hydrated && this.nodeId) {
            const node = this._branchNode();
            if (node) {
                this._policy = node.incoming_policy === 'all' ? 'all' : 'any';
                this._hydrated = true;
            }
        }
    }

    _branchNode() {
        const data = this._editor.state.branchData;
        if (!isPlainObject(data)) return null;
        const nodes = data.nodes;
        if (!isPlainObject(nodes)) return null;
        const node = nodes[this.nodeId];
        return isPlainObject(node) ? node : null;
    }

    _displayNodeName() {
        const node = this._branchNode();
        const name = node === null ? undefined : node.name;
        if (typeof name === 'string' && name.length > 0) {
            return name;
        }
        return this.nodeId;
    }

    override renderHeader() {
        return html`${this.t('incoming_policy_modal.title')}`;
    }

    override renderBody() {
        const showId = this._displayNodeName() !== this.nodeId;
        return html`
            <div>
                <p class="subtitle">
                    ${this.t('incoming_policy_modal.subtitle', { name: this._displayNodeName() })}
                    ${showId
                        ? html`<span class="subtitle-id">${this.nodeId}</span>`
                        : null}
                </p>
            </div>
            <div class="picker-grid">
                <platform-picker-card
                    value="any" icon="list"
                    .selected=${this._policy === 'any'}
                    .title=${this.t('incoming_policy_modal.option_any_title')}
                    .subtitle=${this.t('incoming_policy_modal.option_any_desc')}
                    @select=${() => this._pick('any')}
                >
                </platform-picker-card>
                <platform-picker-card
                    value="all" icon="git-branch"
                    .selected=${this._policy === 'all'}
                    .title=${this.t('incoming_policy_modal.option_all_title')}
                    .subtitle=${this.t('incoming_policy_modal.option_all_desc')}
                    @select=${() => this._pick('all')}
                >
                </platform-picker-card>
            </div>
        `;
    }

    override renderFooter() {
        return html``;
    }

    _pick(policy: string) {
        const data = this._editor.state.branchData;
        if (!isPlainObject(data) || this.nodeId.length === 0) {
            this.close();
            return;
        }
        const nodes = { ...asObject(data.nodes) };
        const node = nodes[this.nodeId];
        if (!node) {
            this.close();
            return;
        }
        nodes[this.nodeId] = { ...node, incoming_policy: policy };
        const next = { ...data, nodes };
        this._editor.updateBranchData({ data: next });
        this.close();
    }
}

customElements.define('flows-incoming-policy-modal', FlowsIncomingPolicyModal);
registerModalKind(FlowsIncomingPolicyModal.modalKind, 'flows-incoming-policy-modal');
