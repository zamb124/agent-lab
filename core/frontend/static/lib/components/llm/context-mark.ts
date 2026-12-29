import { html } from 'lit';

/** The same document mark is animated only during a live summary in the chat. */
export const contextMark = html`<svg class="context-mark" viewBox="0 0 56 48" fill="none" aria-hidden="true">
    <g stroke="currentColor" stroke-width="2" stroke-linecap="round">
        <path class="snippet" d="M7 14h10"/>
        <path class="snippet" d="M2 23h13"/>
        <path class="snippet" d="M8 32h9"/>
    </g>
    <g class="note">
        <rect x="18" y="12" width="25" height="31" rx="6" fill="currentColor" opacity=".18" transform="rotate(-12 30 28)"/>
        <rect x="22" y="8" width="25" height="32" rx="6" fill="var(--context-paper)"/>
        <rect x="22" y="8" width="25" height="32" rx="6" fill="currentColor" fill-opacity=".09" stroke="currentColor" stroke-width="1.7"/>
        <path d="M28 18h7M28 24h13M28 30h9" stroke="currentColor" stroke-linecap="round" stroke-width="2"/>
    </g>
    <path class="glint" fill="currentColor" stroke="var(--context-paper)" stroke-width="2" stroke-linejoin="round"
        d="M46 1Q47 9 55 10Q47 11 46 19Q45 11 37 10Q45 9 46 1Z"/>
</svg>`;
