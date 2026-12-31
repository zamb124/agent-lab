/** Панель подключённых банков строится из интерфейса агента и событий A2A. */
import { chromeIconButtonStyles } from './chrome-icon-button.styles.js';
import { css, html, nothing, svg, LitElement, type TemplateResult } from 'lit';
import { keyed } from 'lit/directives/keyed.js';
import { memoryEntity } from '../blocks/memory.js';
import { flowUIGlyph } from '../utils/glyph.js';
import { flowUIText } from '../utils/text.js';
import type { MemoryActivityEvent, MemoryBankInfo } from '../runtime/memory-activity.js';

const BRAIN_PATHS = svg`
    <path d="M9.5 3.5c-2 0-3.6 1.5-3.6 3.5 0 .5.1 1 .3 1.5-1.3.7-2.2 2-2.2 3.6 0 1.3.6 2.4 1.6 3.1.1 2 1.7 3.5 3.7 3.5.8 0 1.5-.2 2.1-.7V4.2c-.5-.5-1.2-.7-1.9-.7z" fill="#ede9fe"/>
    <path d="M14.5 3.5c2 0 3.6 1.5 3.6 3.5 0 .5-.1 1-.3 1.5 1.3.7 2.2 2 2.2 3.6 0 1.3-.6 2.4-1.6 3.1-.1 2-1.7 3.5-3.7 3.5-.8 0-1.5-.2-2.1-.7V4.2c.5-.5 1.2-.7 1.9-.7z" fill="#c4b5fd"/>
    <path d="M8 8.2c.8-.6 1.9-.4 2.3.5M7.4 12.4c.9-.5 2-.1 2.4.8M16 8.2c-.8-.6-1.9-.4-2.3.5M16.6 12.4c-.9-.5-2-.1-2.4.8" stroke="#7c3aed" stroke-width="1.1" stroke-linecap="round" fill="none"/>
`;

const BRAIN_SVG = html`<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" class="brain-svg">${BRAIN_PATHS}</svg>`;
const BRAIN_SVG_INNER = svg`<svg viewBox="0 0 24 24" fill="none" width="24" height="24" aria-hidden="true">${BRAIN_PATHS}</svg>`;

/** Цвета пузырей по типу сущности — память читается с первого взгляда. */
function entityColor(entityType: string): string {
    if (entityType === 'fact') return '#38bdf8';
    if (entityType === 'note') return '#a78bfa';
    if (entityType === 'company') return '#fbbf24';
    if (entityType === 'person') return '#34d399';
    return '#c084fc';
}

interface Bubble {
    key: string;
    name: string;
    entityType: string;
    uses: number;
}

export class FlowUiMemoryBrains extends LitElement {
    static override properties = {
        banks: { attribute: false },
        events: { attribute: false },
        locale: { attribute: true },
        networkleHref: { attribute: false },
        _open: { state: true },
        _selected: { state: true },
    };

    declare banks: MemoryBankInfo[];
    declare events: MemoryActivityEvent[];
    declare locale: string;
    /** Ссылка в NetWorkle на граф банка — только там, где у пользователя есть NETWORKLE (internal). */
    declare networkleHref: ((namespace: string) => string) | null;
    declare _open: boolean;
    declare _selected: number;

    constructor() {
        super();
        this.banks = [];
        this.events = [];
        this.locale = 'ru';
        this.networkleHref = null;
        this._open = false;
        this._selected = 0;
    }

    static override styles = [chromeIconButtonStyles, css`
        :host { position: relative; display: inline-flex; }
        .cluster { display: inline-flex; align-items: center; gap: 6px; flex-wrap: wrap; }
        .brain-btn { position: relative; }
        .brain-btn[aria-expanded=true] { background: var(--flow-ui-accent-muted); }
        .brain-btn .brain-svg { width: 22px; height: 22px; }
        @media (prefers-reduced-motion: no-preference) {
            .badge { animation: brain-pulse var(--flow-ui-enter); }
        }
        @keyframes brain-pulse { from { transform: scale(.75); opacity: .5; } }
        .badge {
            position: absolute; top: -2px; right: -2px;
            min-width: 15px; height: 15px;
            border-radius: var(--flow-ui-radius-full);
            background: var(--flow-ui-accent);
            color: var(--flow-ui-on-accent); font-size: 10px; font-weight: 700;
            display: inline-flex; align-items: center; justify-content: center;
            padding: 0 3px;
            box-shadow: 0 1px 4px rgba(109,40,217,.5);
            z-index: 2;
        }
        .memory-layer {
            position: fixed; inset: 0; width: 100vw; height: 100dvh;
            max-width: none; max-height: none; margin: 0; padding: 0; border: 0;
            background: transparent; overflow: visible;
        }
        .panel-backdrop {
            position: absolute; inset: 0; z-index: 40;
            background: var(--flow-ui-scrim);
            backdrop-filter: blur(2px);
            animation: fade-in var(--flow-ui-enter);
        }
        @keyframes fade-in { from { opacity: 0; } to { opacity: 1; } }
        .panel {
            position: absolute; top: 0; right: 0; bottom: 0; z-index: 41;
            width: min(400px, 92vw); box-sizing: border-box;
            /* The popover covers the viewport even when the workspace has consumed its top inset. */
            padding: max(var(--platform-safe-top, 0px), env(safe-area-inset-top, 0px)) var(--platform-safe-right, env(safe-area-inset-right, 0px))
                var(--platform-safe-bottom, env(safe-area-inset-bottom, 0px)) 0;
            background: var(--flow-ui-elevated);
            border-left: 1px solid var(--flow-ui-border);
            box-shadow: var(--flow-ui-panel-shadow);
            color: var(--flow-ui-text);
            display: flex; flex-direction: column;
            animation: slide-in var(--flow-ui-enter);
            overflow: hidden;
        }
        @keyframes slide-in { from { transform: translateX(40px); opacity: 0; } to { transform: none; opacity: 1; } }
        .panel-head {
            padding: 18px 20px 12px;
            border-bottom: 1px solid var(--flow-ui-border);
            display: flex; align-items: center; gap: 12px;
        }
        .panel-head .brain-svg { width: 26px; height: 26px; }
        .panel-title { font-size: 15px; font-weight: 650; letter-spacing: .01em; flex: 1; min-width: 0; }
        .panel-sub { font-size: var(--flow-ui-font-size-xs); color: var(--flow-ui-text-secondary); margin-top: 2px; }
        @media (prefers-reduced-motion: reduce) {
            .panel, .panel-backdrop, .panel .feed-item { animation: none; }
        }
        .graph-zone { position: relative; flex: 1 1 46%; min-height: min(240px, 32dvh); overflow: hidden; }
        .graph-svg { width: 100%; height: 100%; display: block; }
        .bubble-label { font-size: 9.5px; fill: var(--flow-ui-text); font-weight: 600; pointer-events: none; text-anchor: middle; }
        .bubble-label-sub { font-size: 8px; fill: var(--flow-ui-text); text-anchor: middle; pointer-events: none; }
        .empty-graph {
            position: absolute; inset: 0;
            display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px;
            color: var(--flow-ui-text-secondary); font-size: 12px; text-align: center; padding: 0 32px;
        }
        .feed { flex: 0 0 auto; max-height: 38%; overflow-y: auto; border-top: 1px solid var(--flow-ui-border); padding: 10px 16px 16px; }
        .feed-title { font-size: var(--flow-ui-font-size-xs); font-weight: 650; text-transform: uppercase; letter-spacing: .08em; color: var(--flow-ui-text-secondary); margin: 4px 4px 8px; }
        .feed-item {
            display: flex; gap: 10px; align-items: flex-start;
            padding: 8px 10px; border-radius: var(--flow-ui-radius-md);
            background: var(--flow-ui-input);
            border: 1px solid var(--flow-ui-border-strong);
            margin-bottom: 6px;
            animation: feed-in .3s ease-out;
        }
        @keyframes feed-in { from { opacity: 0; transform: translateY(-4px); } to { opacity: 1; transform: none; } }
        .feed-dot { width: 8px; height: 8px; border-radius: 50%; margin-top: 5px; flex: none; box-shadow: 0 0 8px currentColor; }
        .feed-body { flex: 1; min-width: 0; font-size: 12px; line-height: 1.45; }
        .feed-names { color: var(--flow-ui-text-secondary); font-size: var(--flow-ui-font-size-xs); margin-top: 2px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .feed-names a { color: inherit; }
        .networkle-link {
            display: inline-flex; align-items: center; justify-content: center;
            min-height: var(--flow-ui-tap); margin: 0 16px 8px; border-radius: var(--flow-ui-radius-md);
            background: var(--flow-ui-accent-muted); color: var(--flow-ui-accent);
            font-size: var(--flow-ui-font-size-sm); font-weight: 550; text-decoration: none;
        }
        .networkle-link:hover { color: var(--flow-ui-text); text-decoration: underline; }
    `];

    private _bankEvents(namespace: string): MemoryActivityEvent[] {
        return this.events.filter((event) =>
            event.kind === 'recall' ? event.namespaces.includes(namespace) : event.namespace === namespace
        );
    }

    /** Пузыри графа: сущности, которые агент реально использовал в этой сессии. */
    private _bubbles(namespace: string): Bubble[] {
        const byKey = new Map<string, Bubble>();
        for (const event of this._bankEvents(namespace)) {
            for (const entity of event.entities) {
                const key = entity.id ?? entity.name;
                const existing = byKey.get(key);
                if (existing) {
                    existing.uses += 1;
                } else {
                    byKey.set(key, { key, name: entity.name, entityType: entity.entityType, uses: 1 });
                }
            }
        }
        return [...byKey.values()].slice(0, 12);
    }

    override updated() {
        const layer = this.renderRoot.querySelector<HTMLElement>('.memory-layer');
        if (layer !== null && !layer.matches(':popover-open') && typeof layer.showPopover === 'function') {
            layer.showPopover();
            layer.querySelector<HTMLButtonElement>('.close-btn')?.focus({ preventScroll: true });
        }
    }

    private _toggle(index: number) {
        if (this._open && this._selected === index) {
            this._open = false;
            return;
        }
        this._selected = index;
        this._open = true;
    }

    private _close() {
        this._open = false;
        this.renderRoot.querySelector<HTMLButtonElement>('.brain-btn[aria-expanded=true]')?.focus({ preventScroll: true });
    }

    private _renderGraph(bank: MemoryBankInfo): TemplateResult {
        const bubbles = this._bubbles(bank.namespace);
        if (bubbles.length === 0) {
            return html`<div class="empty-graph">
                ${BRAIN_SVG}
                <span>${flowUIText(this.locale, 'memory_panel_empty')}</span>
            </div>`;
        }
        // Радиальная раскладка: мозг в центре, записи вокруг — чем чаще использовалась,
        // тем ярче и ближе к центру. Линии-связи градиентные, пузыри светятся.
        const cx = 200;
        const cy = 150;
        const radiusX = 112;
        const radiusY = 88;
        const count = bubbles.length;
        return html`<svg class="graph-svg" viewBox="0 0 400 300" role="img">
            <defs>
                <radialGradient id="hub-glow" cx="50%" cy="50%" r="50%">
                    <stop offset="0" stop-color="#8b5cf6" stop-opacity=".55"/>
                    <stop offset="1" stop-color="#8b5cf6" stop-opacity="0"/>
                </radialGradient>
            </defs>
            <circle cx=${cx} cy=${cy} r="70" fill="url(#hub-glow)"/>
            ${bubbles.map((bubble, index) => {
                const angle = count === 1
                    ? -Math.PI / 2
                    : (index / count) * Math.PI * 2 - Math.PI / 2 + (count === 2 ? Math.PI / 2 : 0);
                const spread = 1 - Math.min(bubble.uses - 1, 3) * 0.09;
                const x = cx + Math.cos(angle) * radiusX * spread;
                const y = cy + Math.sin(angle) * radiusY * spread;
                const color = entityColor(bubble.entityType);
                const glow = Math.min(0.35 + bubble.uses * 0.25, 1);
                const r = 13 + Math.min(bubble.uses, 4) * 2;
                return svg`
                    <line x1=${cx} y1=${cy} x2=${x} y2=${y}
                        stroke=${color} stroke-opacity=${0.45 + glow * 0.4} stroke-width=${1.4 + bubble.uses * 0.5}
                        stroke-dasharray="3 4" class="edge"/>
                    <g class="bubble" style="--float-duration:${3.4 + (index % 4) * 0.7}s;--float-delay:${index * 0.3}s">
                        <circle cx=${x} cy=${y} r=${r + 7} fill=${color} opacity=${0.12 + glow * 0.12}/>
                        <circle cx=${x} cy=${y} r=${r} fill=${color} opacity=${0.5 + glow * 0.5}
                            stroke="rgba(255,255,255,.65)" stroke-width="1.2"/>
                        <text x=${x} y=${y + r + 13} class="bubble-label">${bubble.name.length > 26 ? bubble.name.slice(0, 25) + '…' : bubble.name}</text>
                        ${bubble.uses > 1 ? svg`<text x=${x} y=${y + 3.5} class="bubble-label-sub" font-weight="800">×${bubble.uses}</text>` : nothing}
                    </g>`;
            })}
            <g transform="translate(${cx - 17}, ${cy - 17}) scale(1.42)">${BRAIN_SVG_INNER}</g>
            <style>
                @media (prefers-reduced-motion: no-preference) { .bubble { animation: bubble-float var(--float-duration) ease-in-out var(--float-delay) infinite; } }
                @keyframes bubble-float {
                    0%, 100% { transform: translateY(0); }
                    50% { transform: translateY(-4px); }
                }
            </style>
        </svg>`;
    }

    private _renderFeed(bank: MemoryBankInfo): TemplateResult | typeof nothing {
        const events = this._bankEvents(bank.namespace).slice().reverse().slice(0, 20);
        if (events.length === 0) return nothing;
        return html`<div class="feed">
            <div class="feed-title">${flowUIText(this.locale, 'memory_panel_feed')}</div>
            ${events.map((event) => {
                const isRecall = event.kind === 'recall';
                const color = isRecall ? 'var(--flow-ui-recall)' : 'var(--flow-ui-memory-write)';
                const label = isRecall
                    ? flowUIText(this.locale, 'memory_recall_hits').replace('{count}', String(event.hitCount))
                    : flowUIText(this.locale, 'memory_retain_written');
                const names = event.entities.map((entity, index) => html`${index ? ' · ' : ''}${memoryEntity(entity)}`);
                return html`<div class="feed-item">
                    <span class="feed-dot" style="background:${color};color:${color}"></span>
                    <div class="feed-body">
                        <div>${label}</div>
                        ${names.length ? html`<div class="feed-names">${names}</div>` : nothing}
                    </div>
                </div>`;
            })}
        </div>`;
    }

    private _renderPanel(): TemplateResult | typeof nothing {
        if (!this._open || !this.banks.length) return nothing;
        const bank = this.banks[Math.min(this._selected, this.banks.length - 1)]!;
        const published = bank.namespace.startsWith('publication:');
        return html`
            <div class="memory-layer" popover="manual" @keydown=${(event: KeyboardEvent) => {
                if (event.key === 'Escape') { event.stopPropagation(); this._close(); }
            }}>
                <div class="panel-backdrop" @click=${this._close}></div>
                <div class="panel" role="dialog" aria-label=${bank.name}>
                    <div class="panel-head">
                        ${BRAIN_SVG}
                        <div class="panel-title">
                            ${bank.name}
                            <div class="panel-sub">${flowUIText(this.locale, published ? 'memory_public_read_only' : 'memory_panel_subtitle')}</div>
                        </div>
                        <button class="chrome-icon-btn close-btn" type="button" @click=${this._close} aria-label=${flowUIText(this.locale, 'close_aria')}>${flowUIGlyph('close', 18)}</button>
                    </div>
                    <div class="graph-zone">${this._renderGraph(bank)}</div>
                    ${this._renderFeed(bank)}
                    ${!published && this.networkleHref !== null ? html`<a class="networkle-link" href=${this.networkleHref(bank.namespace)} target="_blank" rel="noopener">
                        ${flowUIText(this.locale, 'memory_panel_open_networkle')} →
                    </a>` : nothing}
                </div>
            </div>`;
    }

    override render(): TemplateResult | typeof nothing {
        if (this.banks.length === 0) return nothing;
        return html`
            <span class="cluster">
                ${this.banks.map((bank, index) => {
                    const bankEvents = this._bankEvents(bank.namespace);
                    return html`<button
                        class="brain-btn chrome-icon-btn" aria-expanded=${this._open && index === this._selected}
                        title=${bank.name}
                        aria-label=${bank.name}
                        @click=${() => this._toggle(index)}>
                        ${BRAIN_SVG}
                        ${bankEvents.length ? keyed(bankEvents.at(-1)?.id, html`<span class="badge">${bankEvents.length}</span>`) : nothing}
                    </button>`;
                })}
            </span>
            ${this._renderPanel()}`;
    }
}

customElements.define('flow-ui-memory-brains', FlowUiMemoryBrains);

declare global {
    interface HTMLElementTagNameMap {
        'flow-ui-memory-brains': FlowUiMemoryBrains;
    }
}
