import { css } from 'lit';

export const landingStoryStyles = css`
    :host {
        display: block;
        box-sizing: border-box;
        max-width: 1160px;
        margin-inline: auto;
        padding: clamp(44px, 7vw, 96px) clamp(20px, 5vw, 64px);
        font: 400 1rem/1.55 var(--font-sans);
        color: var(--marketing-cosmic-text);
    }
    h2, h3, p { margin: 0; overflow-wrap: anywhere; }
    h2, h3 {
        font-weight: 550;
        line-height: 1.15;
        letter-spacing: var(--tracking-tight);
        text-wrap: balance;
    }
    h2 { font-size: clamp(1.9rem, 3.8vw, 3.15rem); max-width: 30ch; }
    h3 { font-size: clamp(1.2rem, 2vw, 1.55rem); }
    .note { color: var(--marketing-cosmic-label); font-size: var(--text-sm); max-width: 75ch; }
    .kicker {
        font: 500 var(--text-sm)/1.4 var(--font-mono);
        color: var(--marketing-cosmic-cyan);
        margin-bottom: var(--space-3);
    }
    a { color: var(--marketing-cosmic-cyan); text-underline-offset: 4px; }
    a:hover { color: var(--marketing-cosmic-text); }
    a:focus-visible, summary:focus-visible, button:focus-visible {
        outline: 2px solid var(--marketing-cosmic-cyan);
        outline-offset: 4px;
    }
    .columns {
        display: grid;
        gap: var(--space-6);
        margin-block: var(--space-8);
        grid-template-columns: repeat(3, minmax(0, 1fr));
    }
    .columns article {
        border-top: 1px solid var(--marketing-cosmic-line-strong);
        padding-top: var(--space-5);
        display: flex;
        flex-direction: column;
        gap: var(--space-3);
        min-width: 0;
    }
    .columns p { color: color-mix(in srgb, var(--marketing-cosmic-text) 62%, var(--marketing-cosmic-muted)); }
    .columns a { margin-top: auto; padding-block: 10px; align-self: flex-start; }
    @media (max-width: 820px) {
        .columns { grid-template-columns: 1fr; }
    }
`;
