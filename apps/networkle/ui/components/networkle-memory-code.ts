import { css, html } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { copyTextToClipboard } from '@platform/lib/utils/clipboard.js';
import '@platform/lib/components/platform-button.js';

export class NetworkleMemoryCode extends PlatformElement {
    static i18nNamespace = 'platform';
    static override properties = {
        text: { attribute: false }, format: { attribute: false }, notice: { state: true },
    };
    declare text: string;
    declare format: 'api' | 'mcp' | 'tool';
    private declare notice: 'copied' | 'select' | undefined;
    private attempt = 0;

    static override styles = [PlatformElement.styles, css`
        :host { display: block; min-width: 0; container-type: inline-size; }
        section { background: var(--bg-primary); border: 1px solid var(--glass-border-medium);
            border-radius: var(--radius-md); padding: var(--space-3); text-align: start; }
        header { display: flex; justify-content: space-between; flex-wrap: wrap;
            align-items: center; gap: var(--space-2); }
        span { font-size: var(--text-xs); color: var(--text-secondary); }
        pre { margin: var(--space-2) 0 0; white-space: pre-wrap; overflow-wrap: anywhere;
            user-select: all; font: var(--font-normal) var(--text-sm)/1.6 var(--font-mono); }
        [role="status"]:not(:empty) { display: block; margin-block-start: var(--space-2); }
        @container (width < 24rem) {
            section { padding: var(--space-2); }
            pre { font-size: var(--text-xs); }
        }
    `];

    override willUpdate(changed: Map<string, unknown>) {
        super.willUpdate(changed);
        if (changed.has('text') || changed.has('format')) {
            this.attempt++;
            this.notice = undefined;
        }
    }

    private async copy() {
        const attempt = ++this.attempt;
        try {
            await copyTextToClipboard(this.text);
            if (attempt === this.attempt) this.notice = 'copied';
        } catch {
            if (attempt === this.attempt) this.notice = 'select';
        }
    }

    override render() {
        const label = { api: 'HTTP API', mcp: 'MCP', tool: 'MCP · tools/call · params' }[this.format];
        return html`<section>
            <header>
                <span>${label}</span>
                <platform-button toolbar variant="secondary" density="compact" data-copy=${this.format}
                    @click=${this.copy}>${this.t('memory_connect.copy_' + this.format)}</platform-button>
            </header>
            <pre><code>${this.text}</code></pre>
            <span role="status">${this.notice ? this.t('memory_connect.' + this.notice) : ''}</span>
        </section>`;
    }
}
customElements.define('networkle-memory-code', NetworkleMemoryCode);
