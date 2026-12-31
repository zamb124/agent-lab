import { css, html, nothing } from 'lit';
import type { McpClient } from '@platform/lib/utils/tauri-desktop-bridge.js';
import type desktop from '../../../../core/i18n/translations/ru/desktop.json';

// Offline marks from LobeHub Icons (Codex and LM Studio) and SVGL. Desktop bundles service_logos.
const marks: Readonly<Record<McpClient, string>> = {
    Codex: 'codex',
    Cursor: 'cursor',
    Kiro: 'kiro',
    'VS Code': 'vscode',
    'Claude Code': 'claude-code',
    OpenCode: 'opencode',
    'GitHub Copilot': 'copilot',
    'LM Studio': 'lmstudio',
};

export const connectionStyles = css`
    .connections {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        justify-content: center;
        gap: var(--space-2);
        padding: var(--space-2) var(--space-3);
        border-bottom: 1px solid var(--border-subtle);
        color: var(--text-secondary);
        font: var(--font-normal) var(--text-sm)/1.25 var(--font-sans);
    }
    .connections .prompt { margin-inline-end: var(--space-1); }
    .connections button {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: var(--space-2);
        min-height: 36px;
        padding: var(--space-1) var(--space-3);
        font: inherit;
        font-weight: var(--font-medium);
        color: var(--text-primary);
        background: var(--bg-surface);
        border: 1px solid var(--border-default);
        border-radius: var(--radius-full);
        box-shadow: var(--glass-shadow-subtle);
        cursor: pointer;
        transition: background-color var(--duration-fast) ease, border-color var(--duration-fast) ease;
    }
    .connections img { display: block; flex: none; }
    .connections :is([data-mcp-client="Cursor"], [data-mcp-client="GitHub Copilot"], [data-mcp-client="LM Studio"]) img { filter: var(--flow-ui-glyph-filter); }
    .connections [data-mcp-client="OpenCode"] img { border-radius: var(--radius-xs); }
    .connections .access {
        color: var(--text-secondary);
        background: transparent;
        border-color: transparent;
        box-shadow: none;
        padding-inline: var(--space-2);
    }
    .connections .access img { filter: var(--flow-ui-glyph-filter); }
    .connections button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
    .connections button:disabled { opacity: .6; cursor: wait; }
    @media (hover: hover) {
        .connections button:hover:enabled {
            color: var(--text-primary);
            background: var(--bg-elevated);
            border-color: var(--border-strong);
        }
    }
    .connections button:active:enabled, .connections button[aria-busy=true] {
        opacity: 1;
        background: var(--accent-subtle);
        border-color: var(--accent);
    }
    .connections [role=status] { flex-basis: 100%; text-align: center; line-height: 1.5; }
    @media (max-width: 1280px) {
        .connections:has([data-mcp-client]:nth-of-type(5)) .prompt { display: none; }
        .connections button { padding-inline: var(--space-2); }
    }
    @media (max-width: 1160px) {
        .connections:has([data-mcp-client]:nth-of-type(5)) .access span { display: none; }
        .connections .access { min-width: 44px; }
    }
    @media (max-width: 1040px) {
        .connections { padding-inline: var(--space-1); gap: var(--space-1); }
        .connections button { min-width: 44px; min-height: 44px; }
        .connections .prompt { display: none; }
        .connections:has([data-mcp-client]:nth-of-type(4)) .access span,
        .connections:has([data-mcp-client]:nth-of-type(6)) [data-mcp-client] span { display: none; }
    }
    @media (max-width: 740px) {
        .connections:has([data-mcp-client]:nth-of-type(4)) [data-mcp-client] span { display: none; }
    }
    @media (max-width: 620px) {
        .connections [data-mcp-client] span { display: none; }
    }
    @media (max-width: 460px) {
        .connections { gap: calc(var(--space-1) / 2); }
        .connections:has([data-mcp-client]) .access span { display: none; }
        .connections:has([data-mcp-client]) button {
            flex: 1 1 0;
            max-width: 44px;
            min-width: 0;
            padding-inline: 0;
        }
    }
    @media (pointer: coarse) {
        .connections button { min-height: 44px; }
    }
    .integrations {
        flex: none; max-height: 34%; overflow: auto; overscroll-behavior: contain; scrollbar-width: thin;
        padding-block: var(--space-2); color: var(--text-secondary);
        font: var(--font-medium) var(--text-sm)/1.45 var(--font-sans);
    }
    .integrations summary { padding: var(--space-2); cursor: pointer; border-radius: var(--radius-md); }
    .integrations summary:hover { background: var(--bg-tertiary); }
    .integrations .connections { border: none; padding: 0; gap: var(--space-1); justify-content: start; }
    .integrations .connections .prompt { display: none; }
    .integrations .connections button:is([data-mcp-client],.access) {
        width: 100%; max-width: none; flex: none; padding-inline: var(--space-2);
        justify-content: start; box-shadow: none; min-height: var(--control-height-compact);
    }
    .integrations .connections button:is([data-mcp-client],.access) span { display: inline; }
    @media (pointer: coarse) {
        .integrations .connections button:is([data-mcp-client],.access), .integrations summary { min-height: var(--control-min-tap-target); }
    }
    @media (prefers-reduced-motion: reduce) {
        .connections button { transition: none; }
    }
`;

interface ConnectionBar {
    clients: readonly McpClient[];
    connecting: McpClient | null;
    text: (key: keyof typeof desktop, vars?: Record<string, string>) => string;
    connect: (client: McpClient) => void;
    manage: () => void;
}

export function renderConnections({ clients, connecting, text, connect, manage }: ConnectionBar) {
    const access = text(clients.length ? 'mcp_manage' : 'mcp_other');
    return html`<div class="connections" role="group" aria-label=${text('mcp_group')}>
        ${clients.length ? html`<span class="prompt">${text('mcp_group')}</span>` : nothing}
        ${clients.map(client => {
            const label = text('mcp_connect', { client });
            return html`<button type="button" data-mcp-client=${client}
                ?disabled=${connecting !== null} aria-busy=${String(connecting === client)}
                title=${label} aria-label=${label} @click=${() => connect(client)}>
                <img src="/static/core/assets/service_logos/clients/${marks[client]}.svg"
                    width="20" height="20" alt="" />
                <span>${client}</span>
            </button>`;
        })}
        <button type="button" class="access" data-action="manage-mcp" title=${access}
            aria-label=${access} @click=${manage}>
            <img src="/static/core/assets/icons/adjustment.svg" width="18" height="18" alt="" />
            <span>${access}</span>
        </button>
        ${connecting === null ? nothing : html`<span role="status">
            ${text('mcp_connecting', { client: connecting })}
        </span>`}
    </div>`;
}
