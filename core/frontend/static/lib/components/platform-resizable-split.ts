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
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';

import { PlatformElement } from '../platform-element/index.js';
import { PointerMoveFrame } from '../utils/pointer-move-frame.js';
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
        side: { type: String, reflect: true },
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

    private drag: { pointerId: number; x: number; size: number; handle: HTMLElement } | null = null;
    private readonly moveFrame = new PointerMoveFrame(event => {
        if (!this.drag) return;
        const delta = event.clientX - this.drag.x;
        this._setSize(this.drag.size + (this.side === 'right' ? -delta : delta));
    });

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
                width: 13px;
                margin: 0 -6px;
                border: none;
                padding: 0;
                background: transparent;
                cursor: col-resize;
                position: relative;
                z-index: 1;
                touch-action: none;
            }

            :host([service-sidebar]) .handle {
                margin-inline-end: -7px;
            }

            .handle::after {
                content: '';
                position: absolute;
                inset: 0 6px;
                background: transparent;
                transition: background-color var(--motion-duration-micro) var(--motion-ease-standard);
            }

            .handle:hover::after,
            .handle.is-active::after {
                background: var(--accent);
            }

            .handle:focus-visible {
                outline: var(--focus-outline);
            }

            @container split (max-width: 640px) {
                .panes, :host([side='right']) .panes {
                    flex-direction: column;
                }

                .side {
                    width: 100%;
                    flex-basis: var(--split-stacked-side-size, 35%);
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
        this._cancelDrag();
        super.disconnectedCallback();
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (this.drag && (this.collapsed || this.disabled || changed.has('side'))) this._cancelDrag();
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
        if (this.drag || this.disabled || this.collapsed || event.button !== 0) return;
        const handle = event.currentTarget;
        if (!(handle instanceof HTMLElement)) return;
        event.preventDefault();
        if (event.isTrusted) handle.setPointerCapture(event.pointerId);
        this.drag = { pointerId: event.pointerId, x: event.clientX, size: this.size, handle };
        handle.classList.add('is-active');
        this._dragUnsubs = [
            this.useDomEvent(window, 'pointermove', (move: PointerEvent) => {
                if (move.pointerId === this.drag?.pointerId) this.moveFrame.schedule(move);
            }),
            this.useDomEvent(window, 'pointerup', (up: PointerEvent) => {
                if (up.pointerId !== this.drag?.pointerId) return;
                this.moveFrame.flush();
                this._finishDrag();
                this._persistSize();
            }),
            this.useDomEvent(window, 'pointercancel', this._onPointerCancel),
            this.useDomEvent(window, 'blur', () => this._cancelDrag()),
            this.useDomEvent(window, 'keydown', (key: KeyboardEvent) => {
                if (key.key !== 'Escape') return;
                key.preventDefault();
                key.stopPropagation();
                this._cancelDrag();
            }, true),
        ];
    }

    private _dragUnsubs: Array<() => void> = [];

    private readonly _onPointerCancel = (event: PointerEvent): void => {
        if (event.pointerId === this.drag?.pointerId) this._cancelDrag();
    };

    private _cancelDrag(): void {
        if (!this.drag) return;
        const initial = this.drag.size;
        this.moveFrame.cancel();
        this._finishDrag();
        this._setSize(initial);
    }

    private _finishDrag(): void {
        if (!this.drag) return;
        const { handle, pointerId } = this.drag;
        this.drag = null;
        handle.classList.remove('is-active');
        if (handle.hasPointerCapture(pointerId)) handle.releasePointerCapture(pointerId);
        for (const unsub of this._dragUnsubs) unsub();
        this._dragUnsubs = [];
    }

    _onHandleKeyDown(event: KeyboardEvent): void {
        if (this.disabled || this.collapsed) return;
        if (this.drag) return;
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
                    class="handle"
                    part="handle"
                    role="separator"
                    tabindex="0"
                    aria-orientation="vertical"
                    aria-valuenow=${this.size}
                    aria-valuemin=${this.minSize}
                    aria-valuemax=${this.maxSize}
                    aria-label=${this.t('resizable_split.handle_aria')}
                    @pointerdown=${this._onPointerDown}
                    @lostpointercapture=${this._onPointerCancel}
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
