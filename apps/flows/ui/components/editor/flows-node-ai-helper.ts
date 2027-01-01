import { companyNamespaceHeader } from '@platform/lib/utils/platform-namespace-header.js';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/flow-ui/components/platform-flow-ui.js';
import '@platform/lib/components/platform-price-chip.js';
import {
    buildLaraFlowsContext,
    flattenLaraFlowsContext,
} from '../../_helpers/lara-node-helper.js';
import { asObject } from '../../_helpers/flows-resolvers.js';
import { createFlowsEditorClientTools } from './flows-editor-client-tools.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';

export class FlowsNodeAiHelper extends PlatformElement {
    static override properties: PropertyDeclarations = {
        flowId: { type: String, attribute: 'flow-id' },
        branchId: { type: String, attribute: 'branch-id' },
        nodeId: { type: String, attribute: 'node-id' },
        draft: { attribute: false },
        nodeTitle: { type: String, attribute: false },
    }
    declare flowId: string;
    declare branchId: string;
    declare nodeId: string;
    declare nodeTitle: string;
    declare draft?: {text: string};

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                flex: 1 1 0;
                height: 100%;
                min-height: 0;
                overflow: hidden;
                background: color-mix(in oklab, var(--bg-secondary) 72%, transparent);
            }

            .chat-shell {
                flex: 1 1 0;
                min-height: 0;
                padding: var(--space-2);
                box-sizing: border-box;
                display: flex;
                flex-direction: column;
                overflow: hidden;
            }

            .target {
                display: flex;
                align-items: center;
                flex-wrap: wrap;
                gap: var(--space-1) var(--space-2);
                padding: var(--space-1) var(--space-2) var(--space-2);
                font-size: var(--text-xs);
                color: var(--text-secondary);
            }
            .target strong {
                color: var(--text-primary);
                overflow: hidden;
                white-space: nowrap;
                text-overflow: ellipsis;
            }
            .target span { overflow-wrap: anywhere; }
            .target .unsaved { color: var(--accent); }

            platform-flow-ui {
                flex: 1 1 0;
                min-height: 0;
                height: 100%;
                --flow-ui-radius: var(--radius-lg);
                --flow-ui-accent: var(--accent);
                --flow-ui-accent-muted: var(--accent-subtle);
                --flow-ui-on-accent: var(--text-inverse);
                /* spa profile clears page fill; keep an opaque surface in the assistant column */
                --flow-ui-page-background: color-mix(in oklab, var(--bg-secondary) 88%, transparent);
                --flow-ui-background: var(--flow-ui-page-background);
            }
        `,
    ];
    private readonly _companyId = this.select(state => state.auth.activeCompanyId);
    private readonly _editor: ControllerFor<'flows/editor'> = this.useOp('flows/editor');
    private readonly _tools = createFlowsEditorClientTools(this._editor, () => this.isConnected
        ? { flowId: this.flowId, branchId: this.branchId, nodeId: this.nodeId } : null, key => this.t(key, null, 'flows'));
    private readonly _getExtraMetadataVariables = () => flattenLaraFlowsContext(this._nodeContext());

    constructor() {
        super();
        this.flowId = '';
        this.branchId = 'base';
        this.nodeId = '';
        this.nodeTitle = '';
    }

    _nodeContext() {
        return buildLaraFlowsContext(
            this._editor.state,
            { flowId: this.flowId, branchId: this.branchId },
            {
                node_id: this.nodeId,
                request_kind: 'node_ai_helper',
                selection_source: 'node_header_ai',
                screen: 'flow_editor_node_ai_helper',
            },
        );
    }

    override render(): TemplateResult | typeof nothing {
        const nodes = asObject(this._editor.state.branchData?.nodes);
        if (!Object.hasOwn(nodes, this.nodeId)) return nothing;
        const context = this._nodeContext();
        return html`
            <div class="chat-shell">
                <div class="target" role="status">
                    <strong title=${this.nodeId}>${this.nodeTitle}</strong>
                    <platform-price-chip action="execution" compact></platform-price-chip>
                    <span>${context.target_branch_id === 'base' ? this.t('floating_panel.base_branch') : context.target_branch_id}</span>
                    ${context.editor_dirty ? html`<span class="unsaved">${this.t('floating_panel.live_draft')}</span>` : nothing}
                </div>
                <platform-flow-ui
                    display="panel"
                    profile="spa"
                    theme="auto"
                    locale="auto"
                    base-url="/flows"
                    flow-id="lara"
                    .getRequestHeaders=${() => companyNamespaceHeader(this._companyId.value)}
                    .composerDraft=${this.draft}
                    branch-id=${context.assistant_branch_id}
                    .getExtraMetadataVariables=${this._getExtraMetadataVariables}
                    .clientToolsHandler=${this._tools}
                ></platform-flow-ui>
            </div>
        `;
    }
}

customElements.define('flows-node-ai-helper', FlowsNodeAiHelper);
