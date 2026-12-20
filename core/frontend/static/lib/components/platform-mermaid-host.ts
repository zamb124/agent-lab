/**
 * platform-mermaid-host — Mermaid SVG в Lit (lazy script, antiscript, platform theme).
 */
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { vizColors, watchVizTheme } from '../utils/viz-theme.js';
import { PlatformElement } from '../platform-element/index.js';

type MermaidApi = typeof import('mermaid').default;

let _mermaidPromise: Promise<MermaidApi> | null = null;
let initializedColors = '';
let _renderSeq = 0;

function loadMermaid(): Promise<MermaidApi> {
    if (!_mermaidPromise) {
        _mermaidPromise = import('mermaid').then((mod) => mod.default);
    }
    return _mermaidPromise;
}

function ensureMermaidInit(mermaid: MermaidApi, host: HTMLElement): void {
    const pick = vizColors(host);
    const primary = pick('--text-primary', '#e2e8f0');
    const secondary = pick('--text-secondary', '#94a3b8');
    const surface = pick('--glass-solid-medium', '#1e293b');
    const accent = pick('--accent', '#3b82f6');
    const border = pick('--glass-border-subtle', '#334155');
    const colors = JSON.stringify([primary, secondary, surface, accent, border]);
    if (initializedColors === colors) return;
    mermaid.initialize({
        startOnLoad: false,
        securityLevel: 'antiscript',
        theme: 'base',
        themeVariables: {
            primaryColor: surface,
            primaryTextColor: primary,
            primaryBorderColor: border,
            lineColor: secondary,
            secondaryColor: accent,
            tertiaryColor: surface,
            background: 'transparent',
            mainBkg: surface,
            nodeBorder: border,
            clusterBkg: surface,
            titleColor: primary,
            edgeLabelBackground: surface,
        },
    });
    initializedColors = colors;
}

export class PlatformMermaidHost extends PlatformElement {
    static override properties: PropertyDeclarations = {
        source: { type: String },
        suspended: { type: Boolean, reflect: true },
        compact: { type: Boolean, reflect: true },
    };

    declare source: string;
    declare suspended: boolean;
    declare compact: boolean;

    private _svgHtml: string;
    private _loadError: string;
    private _bootToken: number;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: flex;
                flex: 1;
                min-width: 0;
                min-height: 0;
                height: 100%;
                width: 100%;
                overflow: auto;
            }
            :host([compact]) {
                flex: none;
                max-height: 320px;
            }
            .diagram {
                flex: 1;
                display: flex;
                align-items: center;
                justify-content: center;
                padding: var(--space-3);
                min-height: 120px;
            }
            .diagram svg {
                max-width: 100%;
                height: auto;
            }
            .state {
                display: flex;
                flex: 1;
                align-items: center;
                justify-content: center;
                color: var(--text-secondary);
                font-size: var(--text-sm);
                padding: var(--space-4);
            }
            .state-error {
                color: var(--error);
                white-space: pre-wrap;
            }
        `,
    ];

    constructor() {
        super();
        this.source = '';
        this.suspended = false;
        this.compact = false;
        this._svgHtml = '';
        this._loadError = '';
        this._bootToken = 0;
        watchVizTheme(this, () => void this._renderDiagram());
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        if (!this.isConnected) return;
        if (changed.has('source') || changed.has('suspended')) {
            void this._renderDiagram();
        }
    }

    override connectedCallback(): void {
        super.connectedCallback();
        if (this.hasUpdated) void this._renderDiagram();
    }

    override disconnectedCallback(): void {
        this._bootToken++;
        super.disconnectedCallback();
    }

    async _renderDiagram(): Promise<void> {
        const token = ++this._bootToken;
        if (this.suspended) {
            return;
        }
        const source = typeof this.source === 'string' ? this.source.trim() : '';
        if (source.length === 0) {
            this._svgHtml = '';
            this._loadError = 'mermaid source required';
            this.requestUpdate();
            return;
        }
        this._loadError = '';
        try {
            const mermaid = await loadMermaid();
            if (token !== this._bootToken) {
                return;
            }
            ensureMermaidInit(mermaid, this);
            const renderId = `platform-mermaid-${++_renderSeq}`;
            const { svg } = await mermaid.render(renderId, source);
            if (token !== this._bootToken) {
                return;
            }
            this._svgHtml = svg;
            this.requestUpdate();
        } catch (error) {
            if (token !== this._bootToken) return;
            this._svgHtml = '';
            this._loadError = error instanceof Error ? error.message : String(error);
            this.requestUpdate();
            this.emit('editor-error', { code: 'mermaid_render_failed', message: this._loadError });
        }
    }

    exportSvgMarkup(): string {
        if (typeof this._svgHtml !== 'string' || this._svgHtml.length === 0) {
            throw new Error('mermaid svg not ready');
        }
        return this._svgHtml;
    }

    override render(): TemplateResult {
        if (this._loadError) {
            return html`<div role="alert" class="state state-error">${this._loadError}</div>`;
        }
        if (!this._svgHtml) {
            return html`<div class="state">Rendering…</div>`;
        }
        return html`<div class="diagram" role="img" aria-label=${this.source} .innerHTML=${this._svgHtml}></div>`;
    }
}

customElements.define('platform-mermaid-host', PlatformMermaidHost);
