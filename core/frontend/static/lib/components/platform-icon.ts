/**
 * Компонент platform-icon.
 *
 * Загружает SVG через events:
 *   icon/ui_asset/load_requested   { name }       → уж в state.icon.uiCache[name]
 *   icon/file_asset/load_requested { basename }   → state.icon.fileCache[basename]
 *
 * Сам компонент не делает HTTP — это работа icon.effect.
 */
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { unsafeHTML } from 'lit/directives/unsafe-html.js';
import { PlatformElement } from '../platform-element/index.js';
import { ICON_EVENTS } from '../events/reducers/icon.js';
import type { IconState } from '../events/reducers/icon.js';
import type { SelectController } from '../events/select-controller.js';
import { platformFileImageVariantUrl } from '../utils/platform-files-url.js';
import { resolveFileIconBasename } from '../utils/file-icons.js';

/** Один и тот же знак команды в меню профиля и в мобильном переключателе. */
export function renderMenuIcon(name: string): TemplateResult {
    return html`<platform-icon tile aria-hidden="true" name=${name} size="26"></platform-icon>`;
}

export class PlatformIcon extends PlatformElement {
    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                width: var(--icon-size, 20px);
                height: var(--icon-size, 20px);
                color: inherit;
            }
            :host([tile]) {
                flex: none;
                box-sizing: border-box;
                padding: var(--space-1);
                border-radius: var(--radius-sm);
                color: var(--icon-tile-ink);
                background: linear-gradient(160deg,
                    color-mix(in srgb, var(--_tile) 76%, white), var(--_tile) 62%,
                    color-mix(in srgb, var(--_tile) 88%, black));
                --_tile: var(--icon-tile-indigo);
            }
            :host([tile]:is([name="calendar"], [name="logout"])) { --_tile: var(--icon-tile-red); }
            :host([tile]:is([name="user"], [name="mail"])) { --_tile: var(--icon-tile-blue); }
            :host([tile]:is([name="download"], [name="building-one"], [name="key"])) { --_tile: var(--icon-tile-slate); }
            :host([tile]:is([name="globe"], [name="help"], [name="chart"])) { --_tile: var(--icon-tile-teal); }
            :host([tile]:is([name="sun"], [name="book-open"])) { --_tile: var(--icon-tile-orange); }
            :host([tile][name="moon"]) { --_tile: var(--icon-tile-night); }
            @media (forced-colors: active) {
                :host([tile]) { background: none; color: ButtonText; }
            }
            svg, img { width: 100%; height: 100%; }
            img { display: block; object-fit: contain; }
            /* Monochrome only when not brand/logo. [colored] keeps asset presentation fills. */
            :host(:not([colored]):not([file-icon])) svg { fill: currentColor; }
            :host(:not([colored]):not([file-icon])) svg path { fill: currentColor; }
            :host([colored]:not([file-icon])) {
                /* Brand/logo mode: do not force currentColor onto SVG paints. */
                color: inherit;
            }
        `,
    ];

    static override properties: PropertyDeclarations = {
        name: { type: String },
        imageUrl: { type: String, attribute: 'image-url' },
        size: { type: Number },
        filled: { type: Boolean, reflect: true },
        colored: { type: Boolean, reflect: true },
        fileIcon: { type: Boolean, reflect: true, attribute: 'file-icon' },
    };

    declare name: string;
    declare imageUrl: string;
    declare size: number;
    declare filled: boolean;
    declare colored: boolean;
    declare fileIcon: boolean;

    private readonly _iconSel: SelectController<IconState>;
    private _renderedSvg = '';

    constructor() {
        super();
        this.name = '';
        this.imageUrl = '';
        this.size = 20;
        this.filled = false;
        this.colored = false;
        this.fileIcon = false;
        this._iconSel = this.select((state) => state.icon);
    }

    // Кэш нужен целиком при смене name, но чужие загрузки не меняют разметку.
    override shouldUpdate(changed: PropertyValues<this>): boolean {
        return !this.hasUpdated || changed.size > 0 || this._resolveSvg() !== this._renderedSvg;
    }

    override updated(changed: PropertyValues<this>): void {
        if (changed.has('size')) {
            this.style.setProperty('--icon-size', `${this.size}px`);
        }
        if (changed.has('name') || changed.has('fileIcon')) {
            this._scheduleLoad();
        }
    }

    _scheduleLoad(): void {
        queueMicrotask(() => {
            if (this.isConnected) {
                this._requestLoad();
            }
        });
    }

    _svgFrom(iconState: IconState): string {
        if (!this.name) {
            return '';
        }
        if (this.fileIcon) {
            const basename = resolveFileIconBasename(this.name);
            const svg = iconState.fileCache[basename];
            return typeof svg === 'string' ? svg : '';
        }
        const svg = iconState.uiCache[this.name];
        return typeof svg === 'string' ? svg : '';
    }

    _requestLoad(): void {
        if (!this.name) {
            return;
        }
        if (this._svgFrom(this._iconSel.value).length > 0) {
            return;
        }
        if (this.fileIcon) {
            const basename = resolveFileIconBasename(this.name);
            if (!this._iconSel.value.loading[`file:${basename}`]) {
                this.dispatch(ICON_EVENTS.FILE_LOAD_REQUESTED, { basename });
            }
            return;
        }
        if (!this._iconSel.value.loading[`ui:${this.name}`]) {
            this.dispatch(ICON_EVENTS.UI_LOAD_REQUESTED, { name: this.name });
        }
    }

    _resolveSvg(): string {
        if (!this.isConnected) {
            return '';
        }
        return this._svgFrom(this._iconSel.value);
    }

    override render(): TemplateResult {
        this._renderedSvg = this._resolveSvg();
        if (this.imageUrl) {
            if (this.name || this.fileIcon) throw new Error('platform-icon: expected one source');
            return html`<img src=${platformFileImageVariantUrl(this.imageUrl, 'sm!sq')} alt="" loading="lazy" />`;
        }
        return html`${unsafeHTML(this._renderedSvg)}`;
    }
}

customElements.define('platform-icon', PlatformIcon);
