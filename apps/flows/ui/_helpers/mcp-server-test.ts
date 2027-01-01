import { css, html, nothing } from 'lit';
import type { PlatformModal } from '@platform/lib/components/glass-modal.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { inlineAlert, inlineSuccess } from '@platform/lib/styles/shared/records.styles.js';

type Result = { toolsCount: number } | { message: string };

export const mcpTestStyles = css`
    .mcp-test-feedback[role="status"] { ${inlineSuccess} }
    .mcp-test-feedback[role="alert"] { ${inlineAlert} }
`;

/** One connection test per modal, shared by the server list, editor and tool picker. */
export class McpServerTest {
    private readonly op;
    private current: { serverId: string; result?: Result } | null = null;

    constructor(private readonly host: PlatformModal) {
        this.op = host.useOp('flows/mcp_server_test');
    }

    reset() {
        this.current = null;
    }

    private async run(serverId: string) {
        const request = { serverId };
        this.current = request;
        this.host.requestUpdate();
        try {
            const data = await this.op.run({ server_id: serverId });
            if (this.current !== request) return;
            if (data === null) {
                if (typeof this.op.error !== 'string') throw new Error('MCP test failed without error message');
                this.current.result = { message: this.op.error };
            } else {
                if (!isPlainRecord(data) || typeof data.tools_count !== 'number') {
                    throw new TypeError('MCP test result must include tools_count');
                }
                this.current.result = { toolsCount: data.tools_count };
            }
        } finally {
            if (this.current === request && !this.current.result) this.current = null;
            this.host.requestUpdate();
        }
    }

    button(serverId: unknown, form = false) {
        if (typeof serverId !== 'string' || !serverId) throw new Error('MCP test requires a server ID');
        const pending = this.current?.serverId === serverId && !this.current.result;
        const title = this.host.t('mcp_servers_modal.action_test_aria');
        return html`
            <platform-button variant="ghost" icon-only density=${form ? nothing : 'dense'}
                ?disabled=${this.op.busy || pending} title=${title}
                aria-label=${title}
                @click=${(event: Event) => {
                    event.stopPropagation();
                    void this.run(serverId);
                }}>
                ${pending ? html`<platform-spinner size="sm"></platform-spinner>`
                    : html`<platform-icon name="check" size="16"></platform-icon>`}
            </platform-button>
        `;
    }

    feedback(serverId: unknown) {
        if (!this.current || this.current.serverId !== serverId || !this.current.result) return nothing;
        const result = this.current.result;
        const ok = 'toolsCount' in result;
        return html`
            <div class="mcp-test-feedback" role=${ok ? 'status' : 'alert'}>
                ${ok ? this.host.t('mcp_servers_modal.test_result_ok', { n: result.toolsCount })
                    : this.host.t('mcp_servers_modal.test_result_error', { message: result.message })}
            </div>
        `;
    }
}
