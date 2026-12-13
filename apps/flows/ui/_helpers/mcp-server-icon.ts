import { html, type TemplateResult } from 'lit';
import '@platform/lib/components/platform-icon.js';

export function renderMcpServerIcon(server: Record<string, unknown> | null | undefined, size = 24): TemplateResult {
    const image = server?.icon_url;
    if (typeof image === 'string' && image.length > 0) {
        return html`<platform-icon .imageUrl=${image} .size=${size} aria-hidden="true"></platform-icon>`;
    }
    switch (server?.server_id) {
        case 'browser': return html`<platform-icon colored name="mcp-browser" .size=${size} aria-hidden="true"></platform-icon>`;
        case 'search': return html`<platform-icon colored name="mcp-search" .size=${size} aria-hidden="true"></platform-icon>`;
        default: return html`<platform-icon name="mcp" .size=${size} aria-hidden="true"></platform-icon>`;
    }
}
