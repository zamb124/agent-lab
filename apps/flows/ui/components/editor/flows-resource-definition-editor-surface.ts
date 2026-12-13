/**
 * Редактор определения ресурса (каталог или ветка) по типу ResourceType.
 * Общий для flows-resource-property-panel и flows-resource-node-editor.
 */

import { html } from 'lit';
import { asString, isPlainObject } from '../../_helpers/flows-resolvers.js';
import '../resources/flows-base-resource-editor.js';
import '../resources/flows-llm-resource-editor.js';
import '../resources/flows-llm-context-resource-editor.js';
import '../resources/flows-code-resource-editor.js';
import '../resources/flows-files-resource-editor.js';
import '../resources/flows-rag-resource-editor.js';
import '../resources/flows-data-table-resource-editor.js';
import '../resources/flows-agent-memory-resource-editor.js';

/**
 * @param {object} resource — view-model с resource_id, resource_type, …
 * @param {(e: CustomEvent) => void} onChange — detail: { resourceId, patch }
 * @param {{ compactHeader?: boolean, flowId?: string, nodeId?: string }} [options]
 */
export function renderResourceDefinitionEditor(
    resource: unknown,
    onChange: (event: CustomEvent) => void,
    options: { compactHeader?: boolean; flowId?: string; nodeId?: string } = {},
) {
    if (!isPlainObject(resource)) {
        return html``;
    }
    const id = typeof resource.resource_id === 'string' ? resource.resource_id : '';
    if (id.length === 0) {
        return html``;
    }
    const compactHeader = options.compactHeader === true;
    const nodeId = typeof options.nodeId === 'string' ? options.nodeId : '';
    const flowId = typeof options.flowId === 'string' ? options.flowId : '';
    switch (resource.resource_type) {
        case 'llm':
            return html`<flows-llm-resource-editor .resourceId=${id} .resource=${resource}
                .compactHeader=${compactHeader}
                @change=${onChange}></flows-llm-resource-editor>`;
        case 'llm_context':
            return html`<flows-llm-context-resource-editor .resourceId=${id} .resource=${resource}
                .compactHeader=${compactHeader}
                @change=${onChange}></flows-llm-context-resource-editor>`;
        case 'rag':
            return html`<flows-rag-resource-editor .resourceId=${id} .resource=${resource}
                .nodeId=${nodeId}
                .compactHeader=${compactHeader}
                @change=${onChange}></flows-rag-resource-editor>`;
        case 'agent_memory':
            return html`<flows-agent-memory-resource-editor .resourceId=${id} .resource=${resource}
                .compactHeader=${compactHeader}
                @change=${onChange}></flows-agent-memory-resource-editor>`;
        case 'data_table':
            return html`<flows-data-table-resource-editor .resourceId=${id} .resource=${resource}
                .flowId=${flowId}
                .compactHeader=${compactHeader}
                @change=${onChange}></flows-data-table-resource-editor>`;
        case 'code':
            return html`<flows-code-resource-editor .resourceId=${id} .resource=${resource}
                .compactHeader=${compactHeader}
                @change=${onChange}></flows-code-resource-editor>`;
        case 'files':
            return html`<flows-files-resource-editor .resourceId=${id} .resource=${resource}
                .compactHeader=${compactHeader}
                @change=${onChange}></flows-files-resource-editor>`;
        default:
            return html`<flows-base-resource-editor .resourceId=${id} .resource=${resource}
                .resourceType=${asString(resource.resource_type)}
                .compactHeader=${compactHeader}
                @change=${onChange}></flows-base-resource-editor>`;
    }
}
