/**
 * Contract panel for platform builtin tools (no editable source).
 */

import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { formatJsonPretty } from '@platform/lib/utils/json-format.js';
import '@platform/lib/components/fields/platform-field.js';
import './flows-base-node-editor.js';
import { asString, isPlainObject } from '../../_helpers/flows-resolvers.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';

export class FlowsBuiltinToolEditor extends PlatformElement {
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
    }
    declare nodeId: string;
    declare flowId: string;
    declare branchId: string;
    declare nodeConfig: Record<string, unknown> | null;
    declare flowNodeType: string;
    declare flowVariables: Record<string, unknown> | null;
    declare graphNodes: Record<string, unknown>[] | null;
    declare previewExecutionState: Record<string, unknown> | null;
    declare dataflowNode: Record<string, unknown> | null;
    declare embedded: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                height: 100%;
                min-height: 0;
            }
            .builtin-contract {
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
                padding: var(--space-1) 0;
            }
            .builtin-defaults {
                display: grid;
                gap: var(--space-3);
                padding: var(--space-3);
                border-radius: var(--radius-md);
                background: var(--glass-tint-medium);
                overflow-wrap: anywhere;
            }
            .builtin-defaults platform-field {
                min-width: 0;
            }
            .builtin-contract summary {
                color: var(--text-secondary);
                font-size: var(--text-sm);
                cursor: pointer;
            }
            .builtin-desc {
                margin: 0;
                font-size: var(--text-sm);
                color: var(--text-secondary);
                line-height: 1.45;
                white-space: pre-wrap;
            }
            .builtin-meta {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-1);
            }
            .builtin-chip {
                display: inline-flex;
                align-items: center;
                font-size: 10px;
                font-weight: var(--font-medium);
                letter-spacing: 0.02em;
                padding: 2px 6px;
                border-radius: var(--radius-full);
                background: var(--accent-subtle);
                color: var(--accent);
            }
            .builtin-chip[data-kind='floor'] {
                background: color-mix(in srgb, var(--warning) 18%, var(--glass-tint-medium));
                color: var(--text-secondary);
            }
            .builtin-section-title {
                margin: 0;
                font-size: var(--text-xs);
                font-weight: var(--font-semibold);
                color: var(--text-tertiary);
                text-transform: uppercase;
                letter-spacing: 0.04em;
            }
            .builtin-schema {
                margin: 0;
                padding: var(--space-3);
                border-radius: var(--radius-md);
                background: var(--glass-tint-medium);
                font-family: var(--font-mono);
                font-size: 11px;
                line-height: 1.4;
                overflow: auto;
                max-height: 320px;
                white-space: pre;
                color: var(--text-secondary);
            }
        `,
    ];

    constructor() {
        super();
        this.nodeId = '';
        this.flowId = '';
        this.branchId = '';
        this.nodeConfig = null;
        this.flowNodeType = 'builtin';
        this.flowVariables = null;
        this.graphNodes = null;
        this.previewExecutionState = null;
        this.dataflowNode = null;
        this.embedded = false;
    }

    _confirmationLabel(floor: string) {
        if (floor === 'preview') {
            return this.t('builtin_tool_editor.confirmation_preview');
        }
        if (floor === 'approval') {
            return this.t('builtin_tool_editor.confirmation_approval');
        }
        return this.t('builtin_tool_editor.confirmation_none');
    }

    _changeSetting(key: string, event: CustomEvent, group?: string) {
        event.stopPropagation();
        const current = this.nodeConfig?.params;
        const params: Record<string, unknown> = isPlainObject(current) ? { ...current } : {};
        const value = asString(event.detail?.value).trim();
        const original = group ? params[group] : params;
        const values: Record<string, unknown> = isPlainObject(original) ? { ...original } : {};
        if (value) values[key] = value;
        else delete values[key];
        if (!group) {
            this.emit('change', { patch: { params: values } });
            return;
        }
        if (Object.keys(values).length) params[group] = values;
        else delete params[group];
        this.emit('change', { patch: { params } });
    }

    _renderDefaults(schema: Record<string, unknown>) {
        if (!this.embedded || !isPlainObject(schema.properties)) return nothing;
        const current = this.nodeConfig?.params;
        const params = isPlainObject(current) ? current : {};
        const renderField = (key: string, setting: string, group?: string) => {
            const profile = group ? params[group] : params;
            const prompt = setting.endsWith('_prompt');
            return html`
                <platform-field
                    type=${prompt ? 'text' : 'string'}
                    mode="edit"
                    .label=${this.t(`builtin_tool_editor.settings.${setting}`)}
                    .placeholder=${prompt
                        ? this.t('builtin_tool_editor.prompt_placeholder')
                        : this.t('builtin_tool_editor.model_placeholder')}
                    .value=${isPlainObject(profile) ? asString(profile[key]) : ''}
                    @change=${(event: CustomEvent) => this._changeSetting(key, event, group)}
                ></platform-field>
            `;
        };
        const controls = Object.entries(schema.properties).flatMap(([key, field]) => {
            if (!isPlainObject(field)) return [];
            const setting = field['x-tool-setting'];
            if (typeof setting === 'string' && setting) return [renderField(key, setting)];
            if (!isPlainObject(setting) || !isPlainObject(setting.fields)) return [];
            return Object.entries(setting.fields).flatMap(([name, label]) =>
                typeof label === 'string' && label ? [renderField(name, label, key)] : []
            );
        });
        if (!controls.length) return nothing;
        return html`
            <section class="builtin-defaults">
                <h4 class="builtin-section-title">${this.t('builtin_tool_editor.defaults')}</h4>
                <p class="builtin-desc">${this.t('builtin_tool_editor.defaults_hint')}</p>
                ${controls}
            </section>
        `;
    }

    override render(): TemplateResult {
        const cfg = isPlainObject(this.nodeConfig) ? this.nodeConfig : {};
        const description = typeof cfg.description! === 'string' ? cfg.description! : '';
        const rawEffects = cfg.effects;
        const effects = Array.isArray(rawEffects)
            ? rawEffects.filter((effect) => typeof effect === 'string')
            : [];
        const confirmationFloor =
            typeof cfg.confirmation_floor! === 'string' && cfg.confirmation_floor.length! > 0
                ? cfg.confirmation_floor!
                : 'none';
        const parametersSchema = isPlainObject(cfg.parameters_schema)
            ? cfg.parameters_schema
            : { type: 'object', properties: {} };
        const schemaText = formatJsonPretty(parametersSchema);

        return html`
            <flows-base-node-editor
                .nodeId=${asString(this.nodeId)}
                .flowId=${asString(this.flowId)}
                .branchId=${asString(this.branchId)}
                .nodeConfig=${cfg}
                .flowNodeType=${'builtin'}
                .flowVariables=${this.flowVariables}
                .graphNodes=${this.graphNodes}
                .previewExecutionState=${this.previewExecutionState}
                .dataflowNode=${this.dataflowNode}
                ?embedded=${this.embedded}
                @change=${(event: CustomEvent) => this.emit('change', event.detail)}
                @delete-node=${(event: CustomEvent) => this.emit('delete-node', event.detail)}
                @duplicate-node=${(event: CustomEvent) => this.emit('duplicate-node', event.detail)}
            >
                <div slot="settings" class="builtin-contract">
                    <div class="builtin-meta">
                        ${effects.map(
                            (effect) => html`
                                <span class="builtin-chip" data-kind="effect">${effect}</span>
                            `,
                        )}
                        <span class="builtin-chip" data-kind="floor">
                            ${this._confirmationLabel(confirmationFloor)}
                        </span>
                    </div>
                    ${this._renderDefaults(parametersSchema)}
                    ${description.length > 0
                        ? html`<details>
                            <summary>${this.t('builtin_tool_editor.instructions')}</summary>
                            <p class="builtin-desc">${description}</p>
                        </details>`
                        : nothing}
                    <details>
                        <summary>${this.t('builtin_tool_editor.parameters')}</summary>
                        <pre class="builtin-schema">${schemaText}</pre>
                    </details>
                </div>
            </flows-base-node-editor>
        `;
    }
}

customElements.define('flows-builtin-tool-editor', FlowsBuiltinToolEditor);
