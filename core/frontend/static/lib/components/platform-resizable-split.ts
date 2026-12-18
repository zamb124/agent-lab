/**
 * Две панели с перетаскиваемой границей.
 *
 * Ширина боковой панели запоминается по `storage-key`, поэтому раскладка
 * переживает перезагрузку. Границу можно двигать и с клавиатуры — иначе
 * панель недоступна тем, кто не пользуется мышью.
 *
 * `collapsed` сжимает боковую панель до `collapsed-size` и убирает ручку,
 * не затирая настроенную ширину: при развороте возвращается прежний размер.
 *
 * @example
 * <platform-resizable-split storage-key="tree" min-size="220" max-size="480">
 *     <nav slot="side">...</nav>
 *     <main>...</main>
 * </platform-resizable-split>
 */

import { css, html } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';

import { PlatformElement } from '../platform-element/index.js';
import { platformStorageKey } from '../utils/storage-keys.js';
import type { PlatformStorageScope } from '../utils/storage-keys.js';
import { storageGet, storageSet } from '../utils/platform-storage.js';

const KEYBOARD_STEP_PX = 16;

export class PlatformResizableSplit extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        size: { type: Number },
        minSize: { type: Number, attribute: 'min-size' },
        maxSize: { type: Number, attribute: 'max-size' },
        side: { type: String },
        /** Ключ внутри scope сервиса; без него раскладка не сохраняется. */
        storageKey: { type: String, attribute: 'storage-key' },
        storageScope: { type: String, attribute: 'storage-scope' },
        disabled: { type: Boolean, reflect: true },
        collapsed: { type: Boolean, reflect: true },
        collapsedSize: { type: Number, attribute: 'collapsed-size' },
    };

    declare size: number;
    declare minSize: number;
    declare maxSize: number;
    declare side: string;
    declare storageKey: string;
    declare storageScope: PlatformStorageScope;
    declare disabled: boolean;
    declare collapsed: boolean;
    declare collapsedSize: number;

    _dragging: boolean;
    _dragOrigin!: number;
    _dragStartSize!: number;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                container: split / inline-size;
                min-width: 0;
                min-height: 0;
                width: 100%;
                height: 100%;
            }

            .panes {
                display: flex;
                height: 100%;
            }

            :host([side='right']) .panes {
                flex-direction: row-reverse;
            }

            .side {
                width: var(--side-width);
                flex: 0 0 auto;
                min-width: 0;
                overflow: hidden;
            }

            .main {
                flex: 1;
                min-width: 0;
                overflow: hidden;
            }

            .handle {
                flex: 0 0 auto;
                width: 5px;
                margin: 0 -2px;
                border: none;
                padding: 0;
                background: transparent;
                cursor: col-resize;
                position: relative;
                z-index: 1;
                touch-action: none;
            }

            :host([service-sidebar]) .handle {
                margin-inline-end: -3px;
            }

            .handle::after {
                content: '';
                position: absolute;
                inset: 0 2px;
                background: transparent;
                transition: background-color 120ms ease;
            }

            .handle:hover::after,
            .handle.is-active::after {
                background: var(--accent);
            }

            .handle:focus-visible {
                outline: 2px solid var(--accent);
                outline-offset: 1px;
            }

            @container split (max-width: 640px) {
                .panes, :host([side='right']) .panes {
                    flex-direction: column;
                }

                .side {
                    width: 100%;
                    flex-basis: 35%;
                    min-height: 0;
                    border-block-end: 1px solid var(--border-subtle);
                }

                .main {
                    min-height: 0;
                }

                .handle {
                    display: none;
                }
            }

            :host([disabled]) .handle,
            :host([collapsed]) .handle {
                display: none;
            }
        `,
    ];

    constructor() {
        super();
        this.size = 260;
        this.minSize = 180;
        this.maxSize = 520;
        this.side = 'left';
        this.storageKey = '';
        this.storageScope = 'core';
        this.disabled = false;
        this.collapsed = false;
        this.collapsedSize = 72;
        this._dragging = false;
        this._onPointerMove = this._onPointerMove.bind(this);
        this._onPointerUp = this._onPointerUp.bind(this);
    }

    override connectedCallback(): void {
        super.connectedCallback();
        if (this.hasAttribute('service-sidebar')) {
            const tokens = getComputedStyle(this);
            this.size = Number.parseFloat(tokens.getPropertyValue('--service-sidebar-width'));
            this.collapsedSize = Number.parseFloat(tokens.getPropertyValue('--service-sidebar-collapsed-width'));
        }
        this._restoreSize();
    }

    override disconnectedCallback(): void {
        super.disconnectedCallback();
        this._detachDragListeners();
    }

    _fullStorageKey(): string | null {
        if (this.storageKey === '') {
            return null;
        }
        return platformStorageKey(this.storageScope, `split.${this.storageKey}`);
    }

    _restoreSize(): void {
        const key = this._fullStorageKey();
        if (key === null) {
            return;
        }
        const stored = storageGet(key);
        if (stored === null) {
            return;
        }
        const parsed = Number.parseInt(stored, 10);
        if (Number.isFinite(parsed)) {
            this.size = this._clamp(parsed);
        }
    }

    _persistSize(): void {
        const key = this._fullStorageKey();
        if (key === null) {
            return;
        }
        storageSet(key, String(this.size));
    }

    _clamp(value: number): number {
        return Math.min(Math.max(value, this.minSize), this.maxSize);
    }

    _setSize(value: number): void {
        const next = this._clamp(value);
        if (next === this.size) {
            return;
        }
        this.size = next;
        this.emit('split-resize', { size: next });
    }

    _sideWidth(): number {
        return this.collapsed ? this.collapsedSize : this.size;
    }

    _onPointerDown(event: PointerEvent): void {
        if (this.disabled || this.collapsed) {
            return;
        }
        event.preventDefault();
        this._dragging = true;
        this._dragOrigin = event.clientX;
        this._dragStartSize = this.size;
        this._dragUnsubs = [
            this.useDomEvent(window, 'pointermove', this._onPointerMove),
            this.useDomEvent(window, 'pointerup', this._onPointerUp),
        ];
        this.requestUpdate();
    }

    private _dragUnsubs: Array<() => void> = [];

    _onPointerMove(event: PointerEvent): void {
        if (!this._dragging) {
            return;
        }
        const delta = event.clientX - this._dragOrigin;
        this._setSize(this.side === 'right' ? this._dragStartSize - delta : this._dragStartSize + delta);
    }

    _onPointerUp(): void {
        if (!this._dragging) {
            return;
        }
        this._dragging = false;
        this._detachDragListeners();
        this._persistSize();
        this.requestUpdate();
    }

    _detachDragListeners(): void {
        for (const unsub of this._dragUnsubs) {
            unsub();
        }
        this._dragUnsubs = [];
    }

    _onHandleKeyDown(event: KeyboardEvent): void {
        if (this.collapsed) {
            return;
        }
        const towardsMain = this.side === 'right' ? 'ArrowLeft' : 'ArrowRight';
        const towardsSide = this.side === 'right' ? 'ArrowRight' : 'ArrowLeft';
        if (event.key === towardsMain) {
            event.preventDefault();
            this._setSize(this.size + KEYBOARD_STEP_PX);
            this._persistSize();
            return;
        }
        if (event.key === towardsSide) {
            event.preventDefault();
            this._setSize(this.size - KEYBOARD_STEP_PX);
            this._persistSize();
        }
    }

    override render(): TemplateResult {
        return html`
            <div class="panes" style=${`--side-width: ${this._sideWidth()}px`}>
                <div class="side" part="side">
                    <slot name="side"></slot>
                </div>
                <div
                    class=${this._dragging ? 'handle is-active' : 'handle'}
                    part="handle"
                    role="separator"
                    tabindex="0"
                    aria-orientation="vertical"
                    aria-valuenow=${this.size}
                    aria-valuemin=${this.minSize}
                    aria-valuemax=${this.maxSize}
                    aria-label=${this.t('resizable_split.handle_aria')}
                    @pointerdown=${this._onPointerDown}
                    @keydown=${this._onHandleKeyDown}
                ></div>
                <div class="main" part="main">
                    <slot></slot>
                </div>
            </div>
        `;
    }
}

customElements.define('platform-resizable-split', PlatformResizableSplit);
