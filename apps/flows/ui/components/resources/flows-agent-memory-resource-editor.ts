/**
 * flows-agent-memory-resource-editor — явное имя NetWorkle namespace памяти.
 */

import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/fields/platform-field.js';
import './flows-base-resource-editor.js';

export class FlowsAgentMemoryResourceEditor extends PlatformElement {
    static i18nNamespace = 'flows';
    static override properties: PropertyDeclarations = {
        resourceId: { type: String },
        resource: { type: Object },
        compactHeader: { type: Boolean, reflect: true, attribute: 'compact-header' },
    };
    declare resourceId: string;
    declare resource: Record<string, unknown> | null;
    declare compactHeader: boolean;

    static override styles: CSSResultGroup = [PlatformElement.styles, css`:host{display:block}`];

    constructor() {
        super();
        this.resourceId = '';
        this.resource = null;
        this.compactHeader = false;
    }

    override render(): TemplateResult {
        const config = this.resource && typeof this.resource.config === 'object' && this.resource.config !== null
            ? this.resource.config as Record<string, unknown>
            : {};
        const namespace = typeof config.namespace === 'string' ? config.namespace : '';
        return html`
            <flows-base-resource-editor
                .resourceId=${this.resourceId}
                .resource=${this.resource}
                resourceType="agent_memory"
                .compactHeader=${this.compactHeader}
                @change=${(e: CustomEvent) => this.emit('change', e.detail)}
            >
                <platform-field
                    slot="settings"
                    type="string"
                    mode="edit"
                    .label=${this.t('agent_memory_resource_editor.field_namespace')}
                    .hint=${this.t('agent_memory_resource_editor.hint_namespace')}
                    .value=${namespace}
                    @change=${(e: CustomEvent) => {
                        const value = typeof e.detail?.value === 'string' ? e.detail.value : '';
                        this.emit('change', {
                            resourceId: this.resourceId,
                            patch: { config: { ...config, namespace: value.trim() } },
                        });
                    }}
                ></platform-field>
            </flows-base-resource-editor>
        `;
    }
}

customElements.define('flows-agent-memory-resource-editor', FlowsAgentMemoryResourceEditor);
