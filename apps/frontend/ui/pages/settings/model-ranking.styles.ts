import { css } from 'lit';
import { iconCommandStyles } from '@platform/lib/styles/shared/button.styles.js';

export const modelRankingStyles = css`
    .ranking {
        --line: var(--glass-border-subtle);
        --violet: color-mix(in srgb, var(--accent) 80%, var(--text-primary));
        --tint: color-mix(in srgb, var(--accent) 10%, transparent);
        color: var(--text-primary); font-size: var(--text-sm); font-variant-numeric: tabular-nums;
        padding: var(--space-2) 0; line-height: 1.45;
    }
    .ranking :is(h2, h3, p) { margin: 0; }
    .ranking h2 { font-size: var(--text-xl); letter-spacing: -.025em; }
    .ranking h3 { font-size: var(--text-lg); letter-spacing: -.015em; overflow-wrap: anywhere; }
    .ranking button { font: inherit; color: inherit; border: 0; background: none; cursor: pointer; }
    .ranking button:focus-visible, .ranking summary:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
    .ranking .muted, .rank-name small, .rank-head { color: var(--text-secondary); font-size: var(--text-xs); }
    .ranking .cluster, .ranking .between { display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; }
    .ranking .between { justify-content: space-between; }
    .mobile-latency { display: none; }
    .rank-title { margin-bottom: var(--space-4); }
    .rank-title .muted { margin-top: var(--space-1); font-size: var(--text-sm); }
    .rank-title .cluster { row-gap: var(--space-1); }
    .rank-summary { display: flex; flex-wrap: wrap; gap: var(--space-1) var(--space-4); }
    .rank-summary b { margin-inline-start: var(--space-1); font-weight: 650; color: var(--text-primary); }
    .rank-summary span:last-child b { color: var(--success); }
    .rank-providers { color: var(--text-secondary); font-size: var(--text-sm); }
    .rank-providers summary { cursor: pointer; width: fit-content; padding-block: var(--space-2); flex-wrap: wrap; }
    .rank-review { color: var(--warning); font-size: var(--text-xs); }
    .rank-providers b {
        border-radius: var(--radius-full); padding: 2px var(--space-2);
        font-size: var(--text-xs); color: var(--violet); background: var(--tint);
    }
    .rank-providers llm-provider-status-strip { margin-block: var(--space-2); }
    .ranking .rank-origin { margin-top: var(--space-1); font-size: var(--text-xs); color: var(--text-secondary); }
    .rank-reasons {
        border-radius: var(--radius-md); padding: var(--space-3);
        background: color-mix(in srgb, var(--warning) 8%, transparent);
        border: 1px solid color-mix(in srgb, var(--warning) 24%, transparent);
    }
    .rank-reasons ul { margin: var(--space-1) 0 0; padding-inline-start: var(--space-4); }
    .rank-reasons li + li { margin-top: var(--space-1); }
    .rank-reasons li::marker { color: var(--warning); }
    .ranking .workbench[data-empty] { grid-template-columns: minmax(0, 1fr); }
    .ranking .workbench {
        display: grid; grid-template-columns: minmax(0, 1fr) clamp(320px, 31%, 410px);
        gap: var(--space-4); align-items: start; margin-top: var(--space-3);
    }
    .ranking .pool, .ranking .inspector {
        min-width: 0; border: 1px solid var(--line); border-radius: var(--radius-lg);
        background: var(--glass-solid-subtle);
    }
    .rank-toolbar { padding: var(--space-3); }
    .rank-toolbar platform-field { flex: 1 1 190px; min-width: 0; max-width: 350px; }
    .ranking .score-filter {
        display: flex; align-items: stretch; padding: 3px; gap: 2px; background: var(--bg-primary);
        border: 1px solid var(--line); border-radius: var(--radius-full);
    }
    .score-filter button { padding: 0 var(--space-3); border-radius: var(--radius-full); min-height: calc(var(--control-height) - 8px); color: var(--text-secondary); }
    .score-filter [aria-pressed=true] { background: var(--tint); color: var(--violet); font-weight: 600; }
    .score-filter b {
        display: inline-block; font-size: var(--text-xs); font-variant-numeric: tabular-nums;
        background: var(--glass-tint-subtle); border-radius: var(--radius-full);
        min-width: 1.4em; padding-inline: var(--space-1); margin-inline-start: var(--space-1);
    }
    .rank-grid {
        display: grid; grid-template-columns: minmax(0, 1fr) 21% 16% 14%; gap: var(--space-3);
        align-items: center; padding: var(--space-3) var(--space-4); text-align: left; width: 100%; box-sizing: border-box;
    }
    .rank-head { border-top: 1px solid var(--line); background: var(--glass-tint-subtle); font-weight: 550; }
    .ranking .rank-row { border-top: 1px solid var(--line); min-height: 78px; }
    .rank-row:last-child { border-radius: 0 0 var(--radius-lg) var(--radius-lg); }
    .rank-row:hover { background: var(--glass-tint-subtle); }
    .rank-row[aria-pressed=true] { background: var(--tint); box-shadow: inset 3px 0 var(--accent); }
    .rank-name { display: flex; gap: var(--space-3); align-items: center; min-width: 0; }
    .rank-name strong, .rank-name small { display: block; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .rank-name strong { font-weight: 600; }
    .rank-name small { margin-top: 3px; }
    .rank-name > span { min-width: 0; }
    .rank-name .monogram {
        flex: 0 0 36px; height: 36px; border-radius: var(--radius-md); display: grid; place-items: center;
        color: var(--violet); background: color-mix(in srgb, var(--accent) 14%, var(--bg-primary));
        font-weight: 650; letter-spacing: -.03em;
    }
    .rank-row:nth-of-type(3n+2) .monogram { color: var(--info); background: color-mix(in srgb, var(--info) 13%, var(--bg-primary)); }
    .rank-row:nth-of-type(3n) .monogram { color: var(--success); background: color-mix(in srgb, var(--success) 12%, var(--bg-primary)); }
    .rank-state { display: inline-flex; align-items: center; gap: 7px; color: var(--text-secondary); font-size: var(--text-xs); font-weight: 550; }
    .rank-state::before { content: ''; width: 7px; height: 7px; flex-shrink: 0; border-radius: 50%; background: currentColor; }
    .rank-state[data-tone=available] { color: var(--success); }
    .rank-state[data-tone=restricted], .rank-state[data-tone=degraded], .rank-state[data-tone=cooldown] { color: var(--warning); }
    .rank-state[data-tone=error] { color: var(--error); }
    .rank-state[data-tone=insufficient]::before { box-shadow: inset 0 0 0 1px currentColor; background: transparent; }
    .rank-score { white-space: nowrap; font-weight: 650; display: flex; align-items: center; gap: var(--space-2); }
    .rank-score meter { flex: 1 1 0; min-width: 0; height: 10px; }
    .rank-score meter::-webkit-meter-bar { background: var(--line); border: none; }
    .rank-score meter::-webkit-meter-optimum-value { background: var(--accent); border-radius: var(--radius-xs); }
    .rank-grid > :last-child { text-align: right; }
    .rank-grid > * { min-width: 0; overflow-wrap: anywhere; }
    .score-filter button { white-space: nowrap; }
    .ranking .inspector {
        position: sticky; top: var(--space-3); padding: var(--space-4); display: grid; gap: var(--space-4);
        background: linear-gradient(145deg, var(--tint), transparent 37%), var(--glass-solid-subtle);
    }
    .ranking .inspector > * { min-width: 0; }
    .rank-metrics { display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); border-block: 1px solid var(--line); padding-block: var(--space-3); }
    .rank-metrics > small { grid-column: 1 / -1; margin-bottom: var(--space-2); color: var(--text-secondary); }
    .rank-metrics > div + div { padding-left: var(--space-3); border-left: 1px solid var(--line); }
    .rank-metrics strong { display: block; font-size: var(--text-lg); font-weight: 600; margin-top: var(--space-1); }
    .rank-detail summary { color: var(--violet); font-weight: 550; }
    .rank-detail .between { padding-top: var(--space-2); font-size: var(--text-xs); }
    .rank-settings { display: grid; gap: var(--space-3); border-top: 1px solid var(--line); padding-top: var(--space-3); }
    .rank-settings platform-field { min-width: 0; }
    .ranking .rank-error { color: var(--error); font-size: var(--text-xs); }
    .rank-info { margin-top: var(--space-4); color: var(--text-secondary); max-width: 80ch; }
    .ranking .rank-info p { margin-top: var(--space-2); }
    .rank-empty { padding: var(--space-4); }
    @container (max-width: 980px) {
        .ranking .workbench { display: flex; flex-direction: column; align-items: stretch; gap: 0;
            border-radius: var(--radius-lg); border: 1px solid var(--line); overflow: hidden; }
        .ranking .pool { display: contents; }
        .rank-row[aria-pressed=true] ~ .rank-row, .workbench[data-creating] .rank-row { order: 2; }
        .workbench .inspector { order: 1; }
        .workbench:not([data-expanded]) .inspector { display: none; }
        .workbench:not([data-expanded]) .rank-row[aria-pressed=true] { background: transparent; box-shadow: none; }
        .workbench:not([data-expanded]) .rank-row { order: 0; }
        .workbench[data-creating] .rank-head { order: 1; }
        .workbench[data-creating] .inspector { order: 0; }
        .ranking .inspector { position: static; border: 0; border-radius: 0; border-top: 1px solid var(--line); }
        .rank-toolbar platform-field { max-width: none; }
    }
    @container (max-width: 620px) {
        .rank-head { display: none; }
        .rank-toolbar platform-field { flex-basis: 100%; }
        .score-filter { width: 100%; }
        .score-filter button { flex: 1; padding-inline: var(--space-1); font-size: var(--text-xs); }
        .score-filter b { margin-inline-start: 1px; }
        .rank-state { grid-column: 1; }
        .rank-grid { grid-template-columns: minmax(0, 1fr) auto; gap: var(--space-2); padding: var(--space-3); }
        .rank-score { grid-column: 2; grid-row: 1; justify-content: end; }
        .rank-score meter { flex: 0 1 45px; width: 45px; }
        .rank-grid > :last-child { color: var(--text-secondary); font-size: var(--text-xs); }
        .rank-detail summary { min-height: var(--control-height); }
        .rank-title .cluster {
            display: grid; width: 100%; gap: var(--space-1);
            grid-template-columns: auto auto auto;
        }
        .rank-title platform-button { display: grid; }
        .mobile-latency { display: inline; }
        .rank-title .muted { margin-bottom: var(--space-1); }
    }
    @container (max-width: 480px) {
        .score-filter button { white-space: normal; }
        .score-filter b { display: block; width: fit-content; margin-inline: auto; }
    }
    @container (max-width: 380px) {
        .rank-title .cluster { grid-template-columns: 1fr var(--control-height) 1.1fr; }
        .rank-title [icon=refresh] { ${iconCommandStyles} }
    }
`;
