/** Both editor and catalog registrations must resolve to the same platform modal stack. */
import { expect } from '../helpers/render.js';
import { getModalTag } from '@platform/lib/utils/modal-registry.js';
import { PlatformModal } from '@platform/lib/components/glass-modal.js';
import '../../../../apps/flows/ui/modals/flows-agent-skill-create-modal.js';
import '../../../../apps/flows/ui/modals/flows-agent-skill-edit-modal.js';
import '../../../../apps/flows/ui/modals/flows-agent-skill-import-modal.js';
import '../../../../apps/flows/ui/modals/flows-agent-skill-picker-modal.js';
import '../../../../apps/flows/ui/modals/flows-api-console-modal.js';
import '../../../../apps/flows/ui/modals/flows-branch-create-modal.js';
import '../../../../apps/flows/ui/modals/flows-browser-preview-modal.js';
import '../../../../apps/flows/ui/modals/flows-canvas-help-modal.js';
import '../../../../apps/flows/ui/modals/flows-code-docs-modal.js';
import '../../../../apps/flows/ui/modals/flows-code-examples-modal.js';
import '../../../../apps/flows/ui/modals/flows-code-modal.js';
import '../../../../apps/flows/ui/modals/flows-code-node-drop-modal.js';
import '../../../../apps/flows/ui/modals/flows-durable-history-modal.js';
import '../../../../apps/flows/ui/modals/flows-edge-condition-modal.js';
import '../../../../apps/flows/ui/modals/flows-embedded-tool-config-modal.js';
import '../../../../apps/flows/ui/modals/flows-employee-settings-modal.js';
import '../../../../apps/flows/ui/modals/flows-flow-create-modal.js';
import '../../../../apps/flows/ui/modals/flows-flow-edit-modal.js';
import '../../../../apps/flows/ui/modals/flows-incoming-policy-modal.js';
import '../../../../apps/flows/ui/modals/flows-integrations-modal.js';
import '../../../../apps/flows/ui/modals/flows-interface-html-editor-modal.js';
import '../../../../apps/flows/ui/modals/flows-interface-template-modal.js';
import '../../../../apps/flows/ui/modals/flows-library-picker-modal.js';
import '../../../../apps/flows/ui/modals/flows-logs-modal.js';
import '../../../../apps/flows/ui/modals/flows-mcp-servers-modal.js';
import '../../../../apps/flows/ui/modals/flows-node-run-result-modal.js';
import '../../../../apps/flows/ui/modals/flows-preview-share-modal.js';
import '../../../../apps/flows/ui/modals/flows-raw-json-modal.js';
import '../../../../apps/flows/ui/modals/flows-sessions-modal.js';
import '../../../../apps/flows/ui/modals/flows-span-details-modal.js';
import '../../../../apps/flows/ui/modals/flows-state-modal.js';
import '../../../../apps/flows/ui/modals/flows-tool-create-modal.js';
import '../../../../apps/flows/ui/modals/flows-tracing-modal.js';
import '../../../../apps/flows/ui/modals/flows-trigger-editor-modal.js';
import '../../../../apps/flows/ui/modals/flows-triggers-modal.js';
import '../../../../apps/flows/ui/modals/flows-variable-editor-modal.js';
import '../../../../apps/flows/ui/modals/flows-variable-mapping-modal.js';
import '../../../../apps/flows/ui/modals/flows-variables-modal.js';

const dialogs: ReadonlyArray<readonly [string, string]> = [
    ['flows.agent_skill_create', 'flows-agent-skill-create-modal'],
    ['flows.agent_skill_edit', 'flows-agent-skill-edit-modal'],
    ['flows.agent_skill_import', 'flows-agent-skill-import-modal'],
    ['flows.agent_skill_picker', 'flows-agent-skill-picker-modal'],
    ['flows.api_console', 'flows-api-console-modal'],
    ['flows.branch_create', 'flows-branch-create-modal'],
    ['flows.browser_preview', 'flows-browser-preview-modal'],
    ['flows.canvas_help', 'flows-canvas-help-modal'],
    ['flows.code_docs', 'flows-code-docs-modal'],
    ['flows.code_examples', 'flows-code-examples-modal'],
    ['flows.code', 'flows-code-modal'],
    ['flows.code_node_drop', 'flows-code-node-drop-modal'],
    ['flows.durable_history', 'flows-durable-history-modal'],
    ['flows.edge_condition', 'flows-edge-condition-modal'],
    ['flows.embedded_tool_config', 'flows-embedded-tool-config-modal'],
    ['flows.employee_settings', 'flows-employee-settings-modal'],
    ['flows.flow_create', 'flows-flow-create-modal'],
    ['flows.flow_edit', 'flows-flow-edit-modal'],
    ['flows.incoming_policy', 'flows-incoming-policy-modal'],
    ['flows.integrations', 'flows-integrations-modal'],
    ['flows.interface_html_editor', 'flows-interface-html-editor-modal'],
    ['flows.interface_template', 'flows-interface-template-modal'],
    ['flows.tool_picker', 'flows-library-picker-modal'],
    ['flows.code_node_templates', 'flows-library-picker-modal'],
    ['flows.logs', 'flows-logs-modal'],
    ['flows.mcp_servers', 'flows-mcp-servers-modal'],
    ['flows.node_run_result', 'flows-node-run-result-modal'],
    ['flows.preview_share', 'flows-preview-share-modal'],
    ['flows.raw_json', 'flows-raw-json-modal'],
    ['flows.sessions', 'flows-sessions-modal'],
    ['flows.span_details', 'flows-span-details-modal'],
    ['flows.state', 'flows-state-modal'],
    ['flows.tool_create', 'flows-tool-create-modal'],
    ['flows.tracing', 'flows-tracing-modal'],
    ['flows.trigger_editor', 'flows-trigger-editor-modal'],
    ['flows.triggers', 'flows-triggers-modal'],
    ['flows.variable_editor', 'flows-variable-editor-modal'],
    ['flows.variable_mapping', 'flows-variable-mapping-modal'],
    ['flows.variables', 'flows-variables-modal'],
];

describe('Flows dialog registration', () => {
    for (const [command, tag] of dialogs) {
        it(`${command} opens a registered UI Kit dialog`, () => {
            expect(getModalTag(command)).to.equal(tag);
            const dialog = customElements.get(tag);
            if (!dialog) throw new Error(`Unregistered element ${tag}`);
            expect(dialog.prototype).to.be.instanceof(PlatformModal);
        });
    }
});
