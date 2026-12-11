/**
 * Мозг памяти в шапке чата: кластер банков памяти — при нескольких банки сливаются
 * в стопку и разворачиваются по наведению/клику. Активный мозг пульсирует, когда
 * агент обращается к памяти. Клик открывает живую панель: граф памяти сессии —
 * записи, которые агент реально использовал в разговоре, светятся — и лента событий.
 *
 * Компонент самодостаточен: всё строится из interface.memory_banks и A2A-стрима,
 * поэтому работает во всех вариантах чата — internal, drawer, embed.
 */

import { css, html, nothing, svg, LitElement, type TemplateResult } from 'lit';
import { flowUIText } from '../utils/text.js';
import type { MemoryActivityEvent, MemoryBankInfo } from '../runtime/memory-activity.js';

const BRAIN_SVG = html`<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" class="brain-svg">
    <path d="M9.5 3.5c-2 0-3.6 1.5-3.6 3.5 0 .5.1 1 .3 1.5-1.3.7-2.2 2-2.2 3.6 0 1.3.6 2.4 1.6 3.1.1 2 1.7 3.5 3.7 3.5.8 0 1.5-.2 2.1-.7V4.2c-.5-.5-1.2-.7-1.9-.7z" fill="#ede9fe"/>
    <path d="M14.5 3.5c2 0 3.6 1.5 3.6 3.5 0 .5-.1 1-.3 1.5 1.3.7 2.2 2 2.2 3.6 0 1.3-.6 2.4-1.6 3.1-.1 2-1.7 3.5-3.7 3.5-.8 0-1.5-.2-2.1-.7V4.2c.5-.5 1.2-.7 1.9-.7z" fill="#c4b5fd"/>
    <path d="M8 8.2c.8-.6 1.9-.4 2.3.5M7.4 12.4c.9-.5 2-.1 2.4.8M16 8.2c-.8-.6-1.9-.4-2.3.5M16.6 12.4c-.9-.5-2-.1-2.4.8" stroke="#7c3aed" stroke-width="1.1" stroke-linecap="round" fill="none"/>
</svg>`;

/** Мозг для вставки ВНУТРЬ svg — lit svg-шаблон, иначе узлы создаются в HTML-namespace. */
const BRAIN_SVG_INNER = svg`<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" class="brain-svg" width="24" height="24">
    <path d="M9.5 3.5c-2 0-3.6 1.5-3.6 3.5 0 .5.1 1 .3 1.5-1.3.7-2.2 2-2.2 3.6 0 1.3.6 2.4 1.6 3.1.1 2 1.7 3.5 3.7 3.5.8 0 1.5-.2 2.1-.7V4.2c-.5-.5-1.2-.7-1.9-.7z" fill="#ede9fe"/>
    <path d="M14.5 3.5c2 0 3.6 1.5 3.6 3.5 0 .5-.1 1-.3 1.5 1.3.7 2.2 2 2.2 3.6 0 1.3-.6 2.4-1.6 3.1-.1 2-1.7 3.5-3.7 3.5-.8 0-1.5-.2-2.1-.7V4.2c.5-.5 1.2-.7 1.9-.7z" fill="#c4b5fd"/>
    <path d="M8 8.2c.8-.6 1.9-.4 2.3.5M7.4 12.4c.9-.5 2-.1 2.4.8M16 8.2c-.8-.6-1.9-.4-2.3.5M16.6 12.4c-.9-.5-2-.1-2.4.8" stroke="#7c3aed" stroke-width="1.1" stroke-linecap="round" fill="none"/>
</svg>`;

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
        active: { type: Boolean },
        locale: { attribute: true },
        networkleHref: { attribute: false },
        _open: { state: true },
        _selected: { state: true },
        _hovered: { state: true },
    };

    declare banks: MemoryBankInfo[];
    declare events: MemoryActivityEvent[];
    declare active: boolean;
    declare locale: string;
    /** Ссылка в NetWorkle на граф банка — только там, где у пользователя есть CRM (internal). */
    declare networkleHref: ((namespace: string) => string) | null;
    declare _open: boolean;
    declare _selected: number;
    declare _hovered: boolean;

    constructor() {
        super();
        this.banks = [];
        this.events = [];
        this.active = false;
        this.locale = 'ru';
        this.networkleHref = null;
        this._open = false;
        this._selected = 0;
        this._hovered = false;
    }

    static override styles = css`
        :host { position: relative; display: inline-flex; }
        .cluster { display: inline-flex; align-items: center; }
        .brain-btn {
            position: relative;
            width: 36px; height: 36px;
            border-radius: 50%;
            border: 1px solid color-mix(in srgb, #7c3aed 45%, transparent);
            background: linear-gradient(145deg, color-mix(in srgb, #7c3aed 22%, var(--flow-ui-card, #fff)), color-mix(in srgb, #7c3aed 8%, var(--flow-ui-card, #fff)));
            box-shadow: 0 2px 10px color-mix(in srgb, #7c3aed 25%, transparent), inset 0 1px 0 rgba(255,255,255,.25);
            cursor: pointer;
            display: inline-flex; align-items: center; justify-content: center;
            padding: 0;
            margin-left: -7px;
            transition: transform .28s cubic-bezier(.34,1.56,.64,1), margin .28s cubic-bezier(.34,1.56,.64,1), box-shadow .2s;
            backdrop-filter: blur(8px);
        }
        .brain-btn:first-child { margin-left: 0; }
        .cluster:hover .brain-btn, .cluster.expanded .brain-btn { margin-left: 5px; transform: scale(1.06); }
        .cluster.panel-open:hover .brain-btn { margin-left: -7px; transform: none; }
        .cluster.panel-open .brain-btn { opacity: .55; }
        .brain-btn:hover { transform: scale(1.14) !important; z-index: 3; box-shadow: 0 4px 18px color-mix(in srgb, #7c3aed 45%, transparent); }
        .brain-btn .brain-svg { width: 21px; height: 21px; filter: drop-shadow(0 1px 2px rgba(124,58,237,.4)); }
        .brain-btn[data-active='true']::after {
            content: '';
            position: absolute; inset: -3px;
            border-radius: 50%;
            border: 2px solid color-mix(in srgb, #7c3aed 65%, transparent);
            animation: brain-pulse 1.6s ease-out infinite;
        }
        .brain-btn[data-active='true'] { box-shadow: 0 0 14px color-mix(in srgb, #7c3aed 55%, transparent); }
        @keyframes brain-pulse {
            0% { transform: scale(.85); opacity: 1; }
            100% { transform: scale(1.35); opacity: 0; }
        }
        .badge {
            position: absolute; top: -4px; right: -4px;
            min-width: 15px; height: 15px;
            border-radius: 999px;
            background: linear-gradient(135deg, #8b5cf6, #6d28d9);
            color: #fff; font-size: 9px; font-weight: 700;
            display: inline-flex; align-items: center; justify-content: center;
            padding: 0 3px;
            box-shadow: 0 1px 4px rgba(109,40,217,.5);
            z-index: 2;
        }
        .memory-layer {
            position: fixed; inset: 0; width: 100vw; height: 100vh;
            max-width: none; max-height: none; margin: 0; padding: 0; border: 0;
            background: transparent; overflow: visible;
        }
        .panel-backdrop {
            position: absolute; inset: 0; z-index: 40;
            background: color-mix(in srgb, #0f0a1e 32%, transparent);
            backdrop-filter: blur(2px);
            animation: fade-in .18s ease-out;
        }
        @keyframes fade-in { from { opacity: 0; } to { opacity: 1; } }
        .panel {
            position: absolute; top: 0; right: 0; bottom: 0; z-index: 41;
            width: min(400px, 92vw);
            background: linear-gradient(160deg, rgba(30,20,54,.97), rgba(17,12,34,.98));
            border-left: 1px solid rgba(139,92,246,.28);
            box-shadow: -12px 0 48px rgba(9,5,25,.6);
            color: #ede9fe;
            display: flex; flex-direction: column;
            animation: slide-in .3s cubic-bezier(.32,.72,.35,1);
            overflow: hidden;
        }
        @keyframes slide-in { from { transform: translateX(40px); opacity: 0; } to { transform: none; opacity: 1; } }
        .panel-head {
            padding: 18px 20px 12px;
            border-bottom: 1px solid rgba(139,92,246,.16);
            display: flex; align-items: center; gap: 12px;
        }
        .panel-head .brain-svg { width: 26px; height: 26px; }
        .panel-title { font-size: 15px; font-weight: 650; letter-spacing: .01em; flex: 1; min-width: 0; }
        .panel-sub { font-size: 11px; color: rgba(196,181,253,.75); margin-top: 2px; }
        .close-btn {
            border: none; background: rgba(139,92,246,.14); color: #c4b5fd;
            width: 28px; height: 28px; border-radius: 50%; cursor: pointer;
            font-size: 14px; line-height: 1;
        }
        .close-btn:hover { background: rgba(139,92,246,.3); color: #fff; }
        .graph-zone { position: relative; flex: 1 1 46%; min-height: 240px; overflow: hidden; }
        .graph-svg { width: 100%; height: 100%; display: block; }
        .bubble-label { font-size: 9.5px; fill: #e9e4ff; font-weight: 600; pointer-events: none; text-anchor: middle; }
        .bubble-label-sub { font-size: 8px; fill: rgba(196,181,253,.8); text-anchor: middle; pointer-events: none; }
        .empty-graph {
            position: absolute; inset: 0;
            display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px;
            color: rgba(196,181,253,.65); font-size: 12px; text-align: center; padding: 0 32px;
        }
        .feed { flex: 0 0 auto; max-height: 38%; overflow-y: auto; border-top: 1px solid rgba(139,92,246,.16); padding: 10px 16px 16px; }
        .feed-title { font-size: 11px; font-weight: 650; text-transform: uppercase; letter-spacing: .08em; color: rgba(196,181,253,.7); margin: 4px 4px 8px; }
        .feed-item {
            display: flex; gap: 10px; align-items: flex-start;
            padding: 8px 10px; border-radius: 12px;
            background: rgba(139,92,246,.08);
            border: 1px solid rgba(139,92,246,.14);
            margin-bottom: 6px;
            animation: feed-in .3s ease-out;
        }
        @keyframes feed-in { from { opacity: 0; transform: translateY(-4px); } to { opacity: 1; transform: none; } }
        .feed-dot { width: 8px; height: 8px; border-radius: 50%; margin-top: 5px; flex: none; box-shadow: 0 0 8px currentColor; }
        .feed-body { flex: 1; min-width: 0; font-size: 12px; line-height: 1.45; }
        .feed-names { color: rgba(196,181,253,.9); font-size: 11px; margin-top: 2px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .networkle-link {
            display: inline-flex; align-items: center; gap: 5px;
            margin: 10px 4px 0; font-size: 11.5px; color: #c4b5fd; text-decoration: none;
        }
        .networkle-link:hover { color: #fff; text-decoration: underline; }
    `;

    /** Свежая активность (последние секунды стрима) — мозг пульсирует. */
    private _activeNamespaces(): Set<string> {
        // Пульс — только пока задача бежит: мозг честно показывает «память работает
        // прямо сейчас», а не светится вечно после завершения хода.
        const active = new Set<string>();
        if (!this.active) return active;
        const tail = this.events.slice(-3);
        for (const event of tail) active.add(event.namespace);
        return active;
    }

    private _bankEvents(namespace: string): MemoryActivityEvent[] {
        // Recall — один логический на сессию: компани-вайд поиск CRM общий для всех
        // банков, поэтому recall-событие живёт в панели каждого банка из namespaces.
        // Retain — per-bank: capture пишет в конкретный банк.
        return this.events.filter((event) =>
            event.kind === 'recall' ? event.namespaces.includes(namespace) : event.namespace === namespace
        );
    }

    /** Пузыри графа: сущности, которые агент реально использовал в этой сессии. */
    private _bubbles(namespace: string): Bubble[] {
        const byKey = new Map<string, Bubble>();
        for (const event of this._bankEvents(namespace)) {
            for (const entity of event.entities) {
                const key = entity.name;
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
                    <g class="bubble" style="animation: bubble-float ${3.4 + (index % 4) * 0.7}s ease-in-out ${index * 0.3}s infinite">
                        <circle cx=${x} cy=${y} r=${r + 7} fill=${color} opacity=${0.12 + glow * 0.12}/>
                        <circle cx=${x} cy=${y} r=${r} fill=${color} opacity=${0.5 + glow * 0.5}
                            stroke="rgba(255,255,255,.65)" stroke-width="1.2"/>
                        <text x=${x} y=${y + r + 13} class="bubble-label">${bubble.name.length > 26 ? bubble.name.slice(0, 25) + '…' : bubble.name}</text>
                        ${bubble.uses > 1 ? html`<text x=${x} y=${y + 3.5} class="bubble-label-sub" fill="#fff" font-weight="800">×${bubble.uses}</text>` : nothing}
                    </g>`;
            })}
            <g transform="translate(${cx - 17}, ${cy - 17}) scale(1.42)">${BRAIN_SVG_INNER}</g>
            <style>
                .bubble { animation-timing-function: ease-in-out; }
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
                const color = isRecall ? '#38bdf8' : '#a78bfa';
                const label = isRecall
                    ? flowUIText(this.locale, 'memory_recall_hits').replace('{count}', String(event.hitCount))
                    : flowUIText(this.locale, 'memory_retain_written');
                const names = event.entities.map((entity) => entity.name).join(' · ');
                return html`<div class="feed-item">
                    <span class="feed-dot" style="background:${color};color:${color}"></span>
                    <div class="feed-body">
                        <div>${label}</div>
                        ${names !== '' ? html`<div class="feed-names">${names}</div>` : nothing}
                    </div>
                </div>`;
            })}
        </div>`;
    }

    private _renderPanel(): TemplateResult | typeof nothing {
        if (!this._open) return nothing;
        const bank = this.banks[Math.min(this._selected, this.banks.length - 1)]!;
        return html`
            <div class="memory-layer" popover="manual">
                <div class="panel-backdrop" @click=${this._close}></div>
                <div class="panel" role="dialog" aria-label=${bank.name}>
                    <div class="panel-head">
                        ${BRAIN_SVG}
                        <div class="panel-title">
                            ${bank.name}
                            <div class="panel-sub">${flowUIText(this.locale, 'memory_panel_subtitle')}</div>
                        </div>
                        <button class="close-btn" @click=${this._close} aria-label="close">✕</button>
                    </div>
                    <div class="graph-zone">${this._renderGraph(bank)}</div>
                    ${this._renderFeed(bank)}
                    ${this.networkleHref !== null ? html`<a class="networkle-link" href=${this.networkleHref(bank.namespace)} target="_blank" rel="noopener">
                        ${flowUIText(this.locale, 'memory_panel_open_networkle')} →
                    </a>` : nothing}
                </div>
            </div>`;
    }

    override render(): TemplateResult | typeof nothing {
        if (this.banks.length === 0) return nothing;
        const active = this._activeNamespaces();
        return html`
            <span class="cluster ${this._open ? 'panel-open' : ''} ${this.banks.length > 1 ? 'expanded-hover' : ''}"
                @mouseenter=${() => { this._hovered = true; }}
                @mouseleave=${() => { this._hovered = false; }}>
                ${this.banks.map((bank, index) => {
                    const bankEvents = this._bankEvents(bank.namespace);
                    const isActive = active.has(bank.namespace) && bankEvents.length > 0;
                    return html`<button
                        class="brain-btn"
                        style="z-index:${this.banks.length - index}"
                        data-active=${isActive ? 'true' : 'false'}
                        title=${bank.name}
                        aria-label=${bank.name}
                        @click=${() => this._toggle(index)}>
                        ${BRAIN_SVG}
                        ${bankEvents.length > 0 ? html`<span class="badge">${bankEvents.length}</span>` : nothing}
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
