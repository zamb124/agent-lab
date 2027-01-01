import { iconTile } from '@platform/lib/styles/shared/icon-tile.styles.js';
/** Per-binding actions shared by LLM nodes and Agent Skills. */
import { statusDot } from '@platform/lib/styles/shared/badge.styles.js';
import { css, html, nothing, type TemplateResult } from 'lit';
import { repeat } from 'lit/directives/repeat.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-switch.js';
import { flowCodeLanguageIconName } from '../../_helpers/flows-code-languages.js';
import { normalizeToolRef } from '../../_helpers/flows-tool-ref.js';
import { getToolLabel, getToolRefVisualMeta, isLocalToolRef, toolRefLanguage } from '../../_helpers/flows-tool-visual.js';

export class FlowsToolList extends PlatformElement {
    static i18nNamespace = 'flows';

    static override properties = {
        tools: { attribute: false },
        onEdit: { attribute: false },
        onPick: { attribute: false },
        onUpdate: { attribute: false },
        onCallType: { attribute: false },
        _expandedId: { state: true },
    };
    declare tools: readonly unknown[];
    declare onEdit: (ref?: unknown) => void;
    declare onPick: (() => void) | undefined;
    declare onUpdate: (tools: unknown[]) => void;
    declare onCallType: ((id: string) => void) | undefined;
    declare _expandedId: string | null;

    constructor() {
        super();
        this.tools = [];
        this._expandedId = null;
    }

    static override styles = [PlatformElement.styles, css`
        :host { display: block; min-width: 0; container-type: inline-size; }
        .actions { display: flex; gap: var(--space-2); margin-block-start: var(--space-2); }
        .actions platform-button { min-width: 0; white-space: nowrap; }
        .actions span { overflow: hidden; text-overflow: ellipsis; }
        @container (max-width: 18rem) {
            .actions { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-1); }
        }
        .tool { border-radius: var(--radius-lg); }
        .tool + .tool { border-top: 1px solid var(--border-subtle); border-radius: 0; }
        .tool[data-expanded] {
            background: var(--bg-elevated);
            border-radius: var(--radius-lg);
            box-shadow: inset 0 0 0 1px var(--border-subtle);
        }
        .row {
            display: flex;
            align-items: center;
            gap: var(--space-1);
            padding: var(--space-2) var(--space-1);
        }
        .edit { flex: 1 1 0; min-width: 0; }
        .symbol {
            ${iconTile(32)}
            color: var(--accent);
            background: var(--accent-subtle);
        }
        .identity {
            display: grid;
            min-width: 0;
            min-block-size: var(--control-height);
            align-content: center;
            gap: 2px;
        }
        .name, .detail { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
        .name { color: var(--text-primary); font-size: var(--text-sm); font-weight: var(--font-semibold); }
        .detail, .note { color: var(--text-secondary); font-size: var(--text-xs); }
        .status {
            display: inline-flex;
            align-items: center;
            gap: var(--space-1);
            color: var(--text-secondary);
            font-size: var(--text-xs);
            margin-inline: var(--space-2);
            white-space: nowrap;
        }
        .status::before {
            ${statusDot}
            content: '';
            background: var(--accent);
        }
        .status[data-strict]::before { background: var(--warning); }
        .settings {
            display: grid;
            gap: var(--space-2);
            padding: var(--space-3);
            margin-inline: var(--space-2);
            border-top: 1px solid var(--border-subtle);
        }
        .note { line-height: 1.5; margin: 0; }
        @container (max-width: 32rem) {
            .status { display: none; }
            .status[data-strict] + .gear { color: var(--warning); }
            .row { gap: 0; padding-inline: 0; }
            .settings { padding-inline: var(--space-1); }
        }
        @container (max-width: 16rem) {
            .row { flex-wrap: wrap; }
            .mode { order: 1; margin-inline-start: var(--space-2); }
            .edit { flex-basis: calc(100% - 6rem); }
        }
    `];

    private _changePolicy(index: number, event: CustomEvent<{ value: boolean }>) {
        event.stopPropagation();
        const tools = [...this.tools];
        const { raw } = normalizeToolRef(tools[index]);
        tools[index] = { ...raw, tool_exception_as_response: event.detail.value };
        this.onUpdate(tools);
    }

    private _row(id: string, ref: Record<string, unknown>, index: number, key: string) {
        const name = getToolLabel(ref);
        const local = isLocalToolRef(ref);
        const isFlow = ref.node_type === 'flow';
        const hasEditor = !!(ref.code || ref.node_type || ref.prompt || ref.mcp_server_id || id.startsWith('mcp:'));
        const language = toolRefLanguage(ref);
        const colored = !local && !isFlow && !id.startsWith('mcp:') && language.length > 0;
        const icon = local ? 'monitor' : colored ? flowCodeLanguageIconName(language)
            : getToolRefVisualMeta(isFlow ? { resource_type: 'flow' } : ref).icon;
        const detail = local ? this.t('llm_node_editor.local_tool_badge') : name === id ? '' : id;
        const enabled = ref.tool_exception_as_response !== false;
        const expanded = this._expandedId === key;
        const settings = () => { this._expandedId = expanded ? null : key; };
        const mode = this.t(enabled ? 'tool_list.return' : 'tool_list.stop');
        return html`
            <div class="tool" role="listitem" data-tool-id=${id} ?data-expanded=${expanded}>
                <div class="row">
                    <platform-button class="edit" variant="ghost" density="compact" block
                        title=${!hasEditor ? this.t('tool_list.settings', { name, mode })
                            : local ? this.t('llm_node_editor.local_tool_hint') : this.t('tool_list.edit', { name })}
                        @click=${hasEditor ? () => this.onEdit(ref) : settings}>
                        <span class="symbol"><platform-icon name=${icon} ?colored=${colored} size="18"></platform-icon></span>
                        <span class="identity">
                            <span class="name">${name}</span>
                            ${detail ? html`<span class="detail">${detail}</span>` : nothing}
                        </span>
                    </platform-button>
                    ${isFlow && this.onCallType ? html`
                        <platform-button class="mode" toolbar variant="secondary" density="dense"
                            data-call-type=${ref.call_type === 'handoff' ? 'handoff' : 'call'}
                            aria-label=${this.t('llm_node_editor.flow_tool_call_type_aria', { name })}
                            title=${this.t('llm_node_editor.flow_tool_call_type_hint')}
                            @click=${() => this.onCallType?.(id)}>
                            ${this.t(ref.call_type === 'handoff' ? 'llm_node_editor.call_type_handoff_short' : 'llm_node_editor.call_type_call_short')}
                        </platform-button>
                    ` : nothing}
                    <span class="status" ?data-strict=${!enabled}>${mode}</span>
                    <platform-button class="gear" variant="ghost" icon-only density="compact"
                        aria-expanded=${expanded ? 'true' : 'false'}
                        aria-label=${this.t('tool_list.settings', { name, mode })}
                        @click=${settings}>
                        <platform-icon name="settings" size="16"></platform-icon>
                    </platform-button>
                    <platform-button class="remove" variant="ghost" icon-only density="compact"
                        aria-label=${this.t('tool_list.remove', { name })}
                        @click=${() => {
                            if (expanded) this._expandedId = null;
                            this.onUpdate(this.tools.filter((_, i) => i !== index));
                        }}>
                        <platform-icon name="x" size="16"></platform-icon>
                    </platform-button>
                </div>
                ${expanded ? html`
                    <div class="settings">
                        ${!hasEditor && ref.description ? html`<p class="note">${ref.description}</p>` : nothing}
                        <platform-switch size="sm" .checked=${enabled} .label=${this.t('tool_list.exception_as_response')}
                            @change=${(e: CustomEvent<{ value: boolean }>) => this._changePolicy(index, e)}
                        ></platform-switch>
                        <p class="note" aria-live="polite">${this.t(enabled ? 'tool_list.return_hint' : 'tool_list.stop_hint')}</p>
                    </div>
                ` : nothing}
            </div>
        `;
    }

    override render(): TemplateResult | typeof nothing {
        return html`
            ${this.tools.length ? html`<div role="list">${repeat(this.tools.map(normalizeToolRef), row => row.key,
                (row, index) => this._row(row.tool_id, row.raw, index, row.key))}</div>` : nothing}
            ${this.onPick ? html`
                <div class="actions">
                    <platform-button variant="secondary" density="compact" @click=${this.onPick}
                        title=${this.t('tool_list.library')}>
                        <platform-icon name="plus" size="14"></platform-icon>
                        <span>${this.t('tool_list.library')}</span>
                    </platform-button>
                    <platform-button class="new-tool" variant="ghost" density="compact" @click=${() => this.onEdit()}
                        title=${this.t('tool_list.create')}>
                        <platform-icon name="code" size="16"></platform-icon>
                        <span>${this.t('tool_list.create')}</span>
                    </platform-button>
                </div>` : nothing}
        `;
    }
}

customElements.define('flows-tool-list', FlowsToolList);
