/**
 * flows-map-node-editor — редактор durable map-ноды.
 *
 * Композиция без дублирования code-node implementation: execution policy
 * редактируется здесь, а item processor code/schema/language — полноценным
 * flows-code-node-editor. События child editor'а всплывают напрямую к surface.
 */

import { css, html } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/fields/platform-field.js';
import './flows-code-node-editor.js';
import { isPlainObject } from '../../_helpers/flows-resolvers.js';

const MAP_MAX_CONCURRENCY_MIN = 1;
const MAP_MAX_CONCURRENCY_MAX = 32;

export class FlowsMapNodeEditor extends PlatformElement {
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        nodeId: { type: String },
        flowId: { type: String },
        branchId: { type: String },
        nodeConfig: { type: Object },
        flowNodeType: { type: String },
        flowVariables: { type: Object },
        graphNodes: { type: Array },
        previewExecutionState: { type: Object },
        dataflowNode: { type: Object },
        embedded: { type: Boolean, reflect: true },
        _maxConcurrencyError: { state: true },
    };

    declare nodeId: string;
    declare flowId: string;
    declare branchId: string;
    declare nodeConfig: Record<string, unknown> | null;
    declare flowNodeType: string;
    declare flowVariables: Record<string, unknown> | null;
    declare graphNodes: unknown[] | null;
    declare previewExecutionState: Record<string, unknown> | null;
    declare dataflowNode: Record<string, unknown> | null;
    declare embedded: boolean;
    declare _maxConcurrencyError: string;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                height: 100%;
                min-height: 0;
            }
            .map-settings {
                flex: 0 0 auto;
                display: grid;
                grid-template-columns: repeat(3, minmax(0, 1fr));
                gap: var(--space-3);
                padding: var(--space-3);
                border-bottom: 1px solid var(--border-subtle);
                background: var(--glass-solid-subtle);
            }
            flows-code-node-editor {
                flex: 1 1 auto;
                min-height: 0;
                height: auto;
            }
            @media (max-width: 760px) {
                .map-settings {
                    grid-template-columns: 1fr;
                }
            }
        `,
    ];

    constructor() {
        super();
        this.nodeId = '';
        this.flowId = '';
        this.branchId = '';
        this.nodeConfig = null;
        this.flowNodeType = 'map';
        this.flowVariables = null;
        this.graphNodes = null;
        this.previewExecutionState = null;
        this.dataflowNode = null;
        this.embedded = false;
        this._maxConcurrencyError = '';
    }

    _config(): Record<string, unknown> {
        return isPlainObject(this.nodeConfig) ? this.nodeConfig : {};
    }

    _numberConfigValue(name: string, fallback: number): number {
        const value = this._config()[name];
        return typeof value === 'number' && Number.isFinite(value) ? value : fallback;
    }

    _stringConfigValue(name: string, fallback: string): string {
        const value = this._config()[name];
        return typeof value === 'string' && value.length > 0 ? value : fallback;
    }

    _emitPatch(patch: Record<string, unknown>): void {
        this.emit('change', { nodeId: this.nodeId, patch });
    }

    _onMaxConcurrencyChange(event: CustomEvent): void {
        event.stopPropagation();
        const value = event.detail?.value;
        if (
            typeof value !== 'number'
            || !Number.isInteger(value)
            || value < MAP_MAX_CONCURRENCY_MIN
            || value > MAP_MAX_CONCURRENCY_MAX
        ) {
            this._maxConcurrencyError = this.t('map_node_editor.max_concurrency_invalid', {
                min: MAP_MAX_CONCURRENCY_MIN,
                max: MAP_MAX_CONCURRENCY_MAX,
            });
            return;
        }
        this._maxConcurrencyError = '';
        this._emitPatch({ max_concurrency: value });
    }

    _onEnumPatch(field: 'failure_policy' | 'side_effect_policy', event: CustomEvent): void {
        event.stopPropagation();
        const value = event.detail?.value;
        if (typeof value !== 'string' || value.length === 0) {
            throw new Error(`flows-map-node-editor: ${field} value required`);
        }
        this._emitPatch({ [field]: value });
    }

    override render(): TemplateResult {
        const maxConcurrency = this._numberConfigValue('max_concurrency', 8);
        const failurePolicy = this._stringConfigValue('failure_policy', 'fail_fast');
        const sideEffectPolicy = this._stringConfigValue('side_effect_policy', 'non_idempotent');
        return html`
            <div class="map-settings" data-testid="map-node-settings">
                <platform-field
                    mode="edit"
                    type="integer"
                    .label=${this.t('map_node_editor.max_concurrency')}
                    .hint=${this.t('map_node_editor.max_concurrency_hint')}
                    .error=${this._maxConcurrencyError}
                    .value=${maxConcurrency}
                    @change=${this._onMaxConcurrencyChange}
                ></platform-field>
                <platform-field
                    mode="edit"
                    type="enum"
                    .label=${this.t('map_node_editor.failure_policy')}
                    .hint=${this.t('map_node_editor.failure_policy_hint')}
                    .value=${failurePolicy}
                    .config=${{
                        values: [
                            { value: 'fail_fast', label: this.t('map_node_editor.failure_fail_fast') },
                            { value: 'collect_errors', label: this.t('map_node_editor.failure_collect_errors') },
                        ],
                    }}
                    @change=${(event: CustomEvent) => this._onEnumPatch('failure_policy', event)}
                ></platform-field>
                <platform-field
                    mode="edit"
                    type="enum"
                    .label=${this.t('map_node_editor.side_effect_policy')}
                    .hint=${this.t('map_node_editor.side_effect_policy_hint')}
                    .value=${sideEffectPolicy}
                    .config=${{
                        values: [
                            { value: 'pure', label: this.t('map_node_editor.side_effect_pure') },
                            { value: 'idempotent', label: this.t('map_node_editor.side_effect_idempotent') },
                            { value: 'non_idempotent', label: this.t('map_node_editor.side_effect_non_idempotent') },
                        ],
                    }}
                    @change=${(event: CustomEvent) => this._onEnumPatch('side_effect_policy', event)}
                ></platform-field>
            </div>
            <flows-code-node-editor
                .nodeId=${this.nodeId}
                .flowId=${this.flowId}
                .branchId=${this.branchId}
                .nodeConfig=${this.nodeConfig}
                .flowNodeType=${'map'}
                .flowVariables=${this.flowVariables}
                .graphNodes=${this.graphNodes}
                .previewExecutionState=${this.previewExecutionState}
                .dataflowNode=${this.dataflowNode}
                ?embedded=${this.embedded}
            ></flows-code-node-editor>
        `;
    }
}

customElements.define('flows-map-node-editor', FlowsMapNodeEditor);
