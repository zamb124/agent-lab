import { html } from 'lit';
import '../components/platform-flow-ui.js';

interface DrawerControls {
    expanded: boolean;
    onUnavailable: () => void;
}

function text(value: unknown): string {
    return typeof value === 'string' ? value : '';
}

/** Both presentations share the same embedded chat and transport contract. */
export function renderEmbed(host: HTMLElement & { config: Record<string, unknown> }, drawer?: DrawerControls) {
    const c = host.config;
    if (!c || typeof c !== 'object') throw new Error(`${host.localName}: config is required`);
    if (!text(c.baseUrl).trim()) throw new Error(`${host.localName}: config.baseUrl is required`);
    const platformUiOrigin = text(c.platformUiOrigin).trim().replace(/\/+$/, '');
    if (platformUiOrigin) host.setAttribute('platform-ui-origin', platformUiOrigin);
    else host.removeAttribute('platform-ui-origin');

    const chat = html`<platform-flow-ui
        embed-id=${text(c.embedId)}
        flow-id=${text(c.flowId)}
        branch-id=${c.branchId || 'default'}
        base-url=${c.baseUrl}
        context-id=${text(c.contextId)}
        company-id=${text(c.companyId)}
        voice-base-url=${text(c.voiceBaseUrl)}
        platform-ui-origin=${platformUiOrigin}
        display=${drawer ? 'drawer' : 'page'}
        profile=${c.profile || 'embed_public'}
        theme=${c.theme || 'auto'}
        locale=${c.locale || 'ru'}
        credentials=${text(c.credentials).trim() ? c.credentials : 'include'}
        assistant-title=${text(c.assistantTitle)}
        ?drawer-expanded=${drawer?.expanded === true}
        .getRequestHeaders=${c.getRequestHeaders}
        .getExtraMetadataVariables=${c.getExtraMetadataVariables}
        .clientToolsHandler=${drawer ? c.clientToolsHandler ?? null : null}
        @flow-ui-unavailable=${drawer?.onUnavailable}
    ></platform-flow-ui>`;
    return { chat, platformUiOrigin };
}
