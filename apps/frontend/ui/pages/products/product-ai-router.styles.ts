import { css } from 'lit';

export const aiRouterStyles = css`
    .router-block {
        box-sizing: border-box;
        overflow-wrap: anywhere;
        max-width: var(--marketing-content-max-width);
        margin-inline: auto;
        padding: var(--marketing-section-padding-y) var(--marketing-section-padding-x);
    }
    .intro, .cache, .columns {
        display: grid;
        grid-template-columns: minmax(0, 1fr) minmax(0, 1.06fr);
        align-items: center;
        gap: var(--space-10);
    }
    h1, h2, h3 {
        font-weight: var(--font-semibold);
        letter-spacing: -.04em;
        text-wrap: balance;
        line-height: 1.08;
        margin-block: var(--space-4);
    }
    h1 {
        font-size: clamp(2.75rem, 5vw, 5.25rem);
        background: var(--marketing-hero-title-gradient);
        background-clip: text;
        color: transparent;
    }
    h2 { font-size: clamp(2rem, 3.6vw, 3.6rem); }
    h3 { font-size: var(--text-xl); }
    .router-block p {
        font-size: var(--text-lg);
        line-height: var(--leading-relaxed);
        color: var(--text-secondary);
        margin: var(--space-3) 0 var(--space-6);
    }
    .eyebrow, .guide, code {
        font: var(--font-medium) var(--text-sm)/1.5 var(--font-mono);
        overflow-wrap: anywhere;
    }
    .eyebrow, .saving { color: var(--marketing-cosmic-cyan); }
    .guide { display: inline-flex; align-items: center; min-height: 48px; color: var(--text-primary); text-underline-offset: var(--space-1); }
    .routing { width: 100%; display: block; margin-block: var(--space-3); }
    .cyan { stop-color: var(--marketing-cosmic-cyan); }
    .violet { stop-color: var(--marketing-cosmic-violet); }
    .pink { stop-color: var(--marketing-cosmic-magenta); }
    .core { fill: var(--bg-elevated); }
    .console {
        border-radius: var(--radius-xl);
        border: 1px solid var(--glass-border-medium);
        padding: clamp(1rem, 2.5vw, 2rem);
        font-variant-numeric: tabular-nums;
    }
    .line, .switch, .actions { display: flex; flex-wrap: wrap; gap: var(--space-2); align-items: center; }
    .line { justify-content: space-between; margin-block: var(--space-2); }
    .intro .switch { justify-content: center; }
    .router-block .explain, .router-block .note { font-size: var(--text-sm); margin-bottom: 0; }
    .explain { text-align: center; min-height: 4.8em; text-wrap: pretty; }
    .columns { grid-template-columns: repeat(3, minmax(0, 1fr)); align-items: start; margin-top: var(--space-10); }
    article { border-top: 1px solid var(--glass-border-strong); padding-top: var(--space-5); }
    .segments { display: flex; gap: var(--space-1); margin-block: var(--space-6); }
    .segments i { flex: 1; height: var(--space-10); border-radius: var(--radius-full); }
    .read { background: var(--marketing-cosmic-cyan); }
    .written { background: var(--marketing-cosmic-magenta); }
    .count { display: grid; grid-template-columns: minmax(0, 1fr) auto; }
    .count span { display: flex; align-items: center; }
    .count strong { white-space: nowrap; }
    .line span i {
        flex-shrink: 0;
        width: var(--space-2);
        height: var(--space-2);
        border-radius: var(--radius-full);
        margin-inline-end: var(--space-2);
    }
    .new { background: var(--marketing-cosmic-violet); }
    .price { margin-top: var(--space-5); padding-top: var(--space-4); border-top: 1px solid var(--glass-border-medium); }
    .price strong { font-size: clamp(2rem, 4vw, 3.2rem); letter-spacing: -.045em; }
    @media (max-width: 900px) {
        h1 { font-size: clamp(2rem, 13vw, 2.75rem); }
        .intro, .columns, .cache { grid-template-columns: minmax(0, 1fr); gap: var(--space-5); }
        .router-block { padding-block: var(--space-6); }
        .intro > div:first-child { text-align: center; }
        .actions { justify-content: center; }
        .columns { margin-top: var(--space-6); }
        .router-block p { font-size: var(--text-base); }
        .router-block .note, .router-block .explain { font-size: var(--text-sm); }
    }
`;
