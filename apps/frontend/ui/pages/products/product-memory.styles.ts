import { responsiveColumns } from '@platform/lib/styles/shared/grid.styles.js';
import { css } from 'lit';

export const memoryStyles = css`
    .memory-hero, .memory-block {
        max-width: var(--marketing-content-max-width);
        margin-inline: auto;
        padding: var(--marketing-section-padding-y) var(--marketing-section-padding-x);
    }
    .memory-hero {
        display: grid;
        grid-template-columns: 1fr 1fr;
        align-items: center;
        gap: var(--space-6);
        padding-top: var(--space-6);
    }
    .intro, .constellation, .timeline { min-width: 0; }
    .eyebrow, .signal span, .satellite {
        font: var(--font-medium) var(--text-sm)/1.5 var(--font-mono);
        color: var(--marketing-cosmic-cyan);
    }
    .eyebrow { text-transform: uppercase; letter-spacing: .12em; }
    h1, .memory-block h2, .memory-heading {
        font-weight: var(--font-semibold);
        line-height: 1.05;
        letter-spacing: -.045em;
        text-wrap: balance;
        margin-block: var(--space-4);
    }
    h1 {
        font-size: clamp(2.5rem, 5.6vw, 5.5rem);
        background: var(--marketing-hero-title-gradient);
        background-clip: text;
        color: transparent;
    }
    .memory-block h2, .memory-heading { font-size: clamp(2rem, 4vw, 3.5rem); }
    .memory-block, .memory-heading { text-align: center; }
    .memory-hero p, .memory-block p {
        color: var(--text-secondary);
        font-size: var(--text-lg);
        line-height: var(--leading-relaxed);
        max-width: 60ch;
        margin: var(--space-3) 0;
    }
    .memory-block > p { margin-inline: auto; }
    .actions, .row, .choices {
        display: flex;
        gap: var(--space-4);
        align-items: center;
        flex-wrap: wrap;
    }
    .actions { margin-top: var(--space-6); }
    .memory-hero a, .memory-block a, .timeline summary {
        color: var(--marketing-cosmic-cyan);
        text-underline-offset: .3em;
        cursor: pointer;
    }
    .constellation {
        position: relative;
        display: grid;
        place-items: center;
        background: radial-gradient(closest-side, transparent 24%, var(--marketing-cosmic-nebula-b) 64%, transparent);
        color: var(--marketing-cosmic-cyan);
        user-select: none;
    }
    .quick {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: var(--space-2);
        margin-top: var(--space-3);
        color: var(--text-secondary);
        font-size: var(--text-sm);
    }
    #memory-connect {
        max-width: 46rem;
        margin: var(--space-6) auto;
        padding: clamp(var(--space-3), 4vw, var(--space-6));
        border: 1px solid var(--glass-border-strong);
        border-radius: var(--radius-xl);
    }
    .halo circle { fill: none; stroke: var(--marketing-cosmic-violet); stroke-width: 36; filter: blur(24px); opacity: .13; }
    .links path { fill: none; stroke: currentColor; stroke-dasharray: 2 5; stroke-width: 1.4; }
    .links circle { fill: currentColor; filter: drop-shadow(0 0 4px currentColor); }
    .constellation svg { width: 100%; overflow: visible; }
    .cyan { stop-color: var(--marketing-cosmic-cyan); }
    .violet { stop-color: var(--marketing-cosmic-violet); }
    .pink { stop-color: var(--marketing-cosmic-magenta); }
    .signal, .satellite { position: absolute; text-align: center; }
    .signal strong {
        display: block;
        font-size: clamp(1.3rem, 3vw, 2.5rem);
        letter-spacing: -.04em;
        color: var(--text-primary);
    }
    .satellite, .nodes button {
        cursor: pointer;
        appearance: none;
    }
    .satellite:hover, .nodes button:hover { color: var(--marketing-cosmic-cyan); }
    .satellite:focus-visible, .nodes button:focus-visible {
        outline: 2px solid var(--marketing-cosmic-cyan);
        outline-offset: 4px;
    }
    .satellite {
        background: var(--bg-elevated);
        border: 1px solid var(--glass-border-strong);
        border-radius: var(--radius-lg);
        padding: var(--space-2) var(--space-4);
        color: var(--text-primary);
    }
    .satellite span { display: block; font-size: var(--text-xs); color: var(--text-secondary); }
    .satellite s { color: var(--text-secondary); }
    .satellite strong { font-size: var(--text-base); }
    .satellite[aria-pressed="true"], [data-phase="2"]:not([data-disconnected]) .moment {
        border-color: var(--marketing-cosmic-cyan);
        color: var(--marketing-cosmic-cyan);
    }
    .subject { left: 2%; top: 11%; }
    .moment { right: 2%; bottom: 11%; }
    .timeline details p {
        padding-inline-start: var(--space-4);
        border-inline-start: 2px solid var(--marketing-cosmic-cyan);
        font-size: var(--text-base);
        color: var(--text-primary);
        max-width: none;
        margin-bottom: 0;
    }
    .graph {
        display: grid;
        grid-template-columns: 1fr .8fr 2fr;
        align-items: center;
        margin: var(--space-10) auto 0;
        max-width: 64rem;
        text-align: start;
    }
    .nodes { display: grid; grid-auto-rows: 3.75rem; align-items: center; }
    .nodes button {
        text-align: start;
        font: inherit;
        font-weight: var(--font-medium);
        color: var(--text-primary);
        padding: var(--space-3);
        border: 1px solid var(--glass-border-medium);
        border-radius: var(--radius-lg);
        background: var(--bg-elevated);
    }
    .nodes span { font: var(--text-sm) var(--font-mono); margin-right: var(--space-2); color: var(--text-secondary); }
    .nodes button[aria-pressed="true"] {
        background: var(--marketing-cosmic-nebula-b);
        border-color: var(--marketing-cosmic-cyan);
    }
    .nodes button[aria-pressed="true"] span { color: var(--marketing-cosmic-cyan); }
    .graph svg { height: 100%; width: 100%; overflow: visible; z-index: 1; pointer-events: none; }
    .graph svg g { color: var(--marketing-cosmic-line-strong); }
    .graph .downlink { display: none; color: var(--marketing-cosmic-cyan); }
    .graph .active { filter: drop-shadow(0 0 5px currentColor); }
    .graph path { fill: none; stroke: currentColor; stroke-width: 1.5; vector-effect: non-scaling-stroke; }
    .graph svg circle { fill: currentColor; }
    .graph svg > circle, .graph svg .active { color: var(--marketing-cosmic-cyan); }
    .graph svg > circle:first-of-type { opacity: .2; }
    .reading {
        display: grid;
        align-items: center;
        align-self: stretch;
        padding: clamp(var(--space-5), 3.5vw, var(--space-10));
        border-radius: var(--radius-xl);
        background: radial-gradient(ellipse at left, var(--marketing-cosmic-nebula-b), transparent 80%), var(--bg-elevated);
        border: 1px solid var(--marketing-cosmic-line-strong);
    }
    .reading h3 { font-size: clamp(1.5rem, 2.1vw, 2rem); margin: var(--space-3) 0; letter-spacing: -.035em; }
    .reading p { font-size: var(--text-base); margin: 0; }
    .reading article { grid-area: 1 / 1; }
    .reading article[hidden] { display: block; visibility: hidden; }
    [data-phase="1"] .orbits { transform: rotate(32deg); }
    [data-phase="2"] .orbits { transform: rotate(64deg); }
    [data-phase="3"] .orbits { transform: rotate(96deg); opacity: .36; }
    [data-phase="0"] .latest, [data-phase="3"] .links, [data-disconnected] .links { visibility: hidden; }
    [data-disconnected] .orbits { opacity: .22; filter: grayscale(1); }
    [data-disconnected] .signal span { color: var(--text-secondary); }
    [data-phase="0"] .first, :is([data-phase="1"], [data-phase="2"]) .latest {
        stroke-width: 2.5;
        stroke-dasharray: 8 6;
        filter: drop-shadow(0 0 5px currentColor);
    }
    .compare {
        border-radius: var(--radius-lg);
        border: 1px solid var(--glass-border-medium);
        background: var(--bg-elevated);
        padding: var(--space-1);
    }
    @media (prefers-reduced-motion: no-preference) {
        @keyframes transmit { to { stroke-dashoffset: -42; } }
        @keyframes reveal { from { opacity: .1; } to { opacity: 1; } }
        .reading article:not([hidden]) { animation: reveal 220ms ease-out; }
        .graph .active path { stroke-dasharray: 6 4; animation: transmit 1s linear 2; }
        .constellation:not([data-disconnected]) .links path { animation: transmit 1.6s linear; }
        .orbits { animation: reveal 500ms ease-out; transition: transform 650ms ease-out, opacity 280ms ease-out; }
    }
    .timeline {
        scroll-margin-top: var(--space-6);
        grid-column: 1 / -1;
        border: 1px solid var(--glass-border-medium);
        border-radius: var(--radius-xl);
        padding: var(--space-6);
    }
    .row { justify-content: space-between; }
    .row + .row {
        padding-top: var(--space-5);
        margin-top: var(--space-4);
        border-top: 1px solid var(--marketing-cosmic-line-strong);
        margin-bottom: var(--space-3);
    }
    .row h2 { font-size: var(--text-xl); margin: 0; }
    .row p { font-size: var(--text-base); margin-bottom: 0; }
    .choices { gap: var(--space-1); justify-content: center; }
    .memory-block .choices { margin-block: var(--space-6); }
    .tour figure { background: var(--bg-elevated); isolation: isolate; }
    .tour figcaption, .tour-footer {
        display: flex;
        gap: var(--space-3);
        align-items: center;
        justify-content: space-between;
        flex-wrap: wrap;
        padding: var(--space-4) var(--space-5);
        text-align: start;
    }
    .tour figcaption div { display: flex; flex: 1 1 24rem; gap: var(--space-3); align-items: center; }
    .tour figcaption strong { font-size: var(--text-base); font-weight: var(--font-medium); text-wrap: pretty; }
    .tour figcaption span { white-space: nowrap; }
    .tour-footer { font-size: var(--text-sm); padding-block: var(--space-2); }
    .tour .frame {
        aspect-ratio: 16 / 9;
        overflow: auto;
        scrollbar-width: thin;
        scrollbar-color: var(--glass-border-strong) transparent;
        border-block: 1px solid var(--glass-border-medium);
    }
    .tour .frame:focus-visible { outline: 2px solid var(--marketing-cosmic-cyan); outline-offset: -3px; }
    .tour .frame img { width: var(--tour-zoom); max-width: none; }
    .tour [data-shot="1"] { --tour-zoom: 128%; }
    .tour [data-shot="2"] { --tour-zoom: 155%; }
    .tour [data-shot="3"] { --tour-zoom: 148%; }
    .tour [data-shot="4"] { --tour-zoom: 155%; }
    .tour [data-overview] .frame { aspect-ratio: auto; }
    .tour [data-overview] .frame img { width: 100%; }
    @media (max-width: 760px) {
        .tour figcaption, .tour-footer { padding: var(--space-3); gap: var(--space-2); }
        .tour figcaption div { display: grid; gap: var(--space-1); }
        .tour figcaption strong { font-size: var(--text-sm); }
        .tour .frame { aspect-ratio: 1 / 1; }
        .tour figure:not([data-overview]) img { width: calc(var(--tour-zoom) * 2.25); }
    }
    .trial dl {
        display: grid;
        ${responsiveColumns('auto-fit', 13, 'rem')}
        margin: var(--space-6) auto;
        border-block: 1px solid var(--glass-border-medium);
    }
    .trial dl > div { display: flex; flex-direction: column-reverse; padding: var(--space-5); gap: var(--space-1); }
    .trial dd { color: var(--marketing-cosmic-cyan); margin: 0; font-size: clamp(3rem, 6vw, 5rem); font-weight: var(--font-semibold); }
    .trial dt { color: var(--text-secondary); }
    .routes {
        display: grid;
        grid-template-columns: repeat(2, minmax(0, 1fr));
        text-align: start;
        gap: var(--space-6);
        margin-top: var(--space-10);
    }
    .routes a {
        padding-top: var(--space-5);
        border-top: 1px solid var(--marketing-cosmic-line-strong);
        text-decoration: none;
        font-size: var(--text-xl);
    }
    .routes a:hover strong { text-decoration: underline; }
    @media (max-width: 760px) {
        .memory-hero, .routes { grid-template-columns: minmax(0, 1fr); }
        .satellite { padding: var(--space-1) var(--space-2); }
        .satellite strong { font-size: var(--text-sm); }
        .subject { top: 4%; left: 0; }
        .moment { bottom: 4%; right: 0; }
        .graph { grid-template-columns: minmax(10rem, 1.6fr) 1fr; max-width: 28rem; margin-top: var(--space-5); }
        .graph svg { width: 76%; }
        .graph .downlink { display: block; }
        .nodes { grid-auto-rows: 3.25rem; }
        .nodes button { font-size: var(--text-sm); padding: var(--space-2) var(--space-3); min-height: 2.75rem; }
        .nodes span { font-size: var(--text-xs); }
        .reading { grid-column: 1 / -1; background-position: top right; }
        .intro { text-align: center; }
        .intro p { font-size: var(--text-base); line-height: 1.5; text-wrap: pretty; }
        .actions { margin-top: var(--space-4); gap: var(--space-2); }
        .quick a { font-size: var(--text-sm); }
        .quick { margin-top: var(--space-2); gap: var(--space-1); }
        .quick span { font-size: var(--text-xs); }
        .actions, .row, .quick { justify-content: center; }
        .timeline { padding: var(--space-4); }
        .constellation { width: min(100%, 24rem); margin-inline: auto; }
        .choices { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); justify-items: center; }
        .signal span, .satellite { font-size: var(--text-xs); }
        .row > div { width: 100%; }
    }
`;
