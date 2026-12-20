/**
 * platform-bottom-sheet — базовый компонент нижнего экрана (mobile shell 2026).
 *
 * Принцип:
 *   - Конкретные листы (kind = '<scope>.<name>') наследуются от PlatformBottomSheet,
 *     перекрывают renderBody() (+ опц. heading, snap, dismissible).
 *   - При импорте файла лист сам регистрирует свой kind в bottom-sheet-registry.
 *   - PlatformBottomSheetStack рендерит лист в DOM по state.bottomSheets.stack,
 *     проставляет `_sheetId`, `_sheetKind`, `props`, `open=true`. На закрытие
 *     dispatch'ит UI_BOTTOM_SHEET_CLOSED, чтобы reducer убрал элемент из стека.
 *
 * Поведение:
 *   - Появляется снизу, плавный slide-up + scrim. Drag-handle сверху + swipe-down закрывает.
 *   - Snap-points через property `snap`: 'half' | 'full'. По умолчанию 'half'.
 *   - Размещается в `document.body`, чтобы предки с backdrop-filter
 *     не ломали position:fixed (как у glass-modal).
 *   - Z-index: --platform-bottom-sheet-z-index.
 *
 * Запрет: ни fetch, ни прямого dispatch с обходом контракта. Только helpers.
 */

import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../../platform-element/index.js';
import { CoreEvents } from '../../events/contract.js';
import { waitForPlatformMotion } from '../../utils/motion.js';
import { nextModalLayerZIndex, trackModalLayer } from '../../utils/modal-z-stack.js';
import '../platform-icon.js';

const SNAP_HALF = 'half';
const SNAP_FULL = 'full';
const SWIPE_CLOSE_THRESHOLD_PX = 80;

function pointerTarget(event: PointerEvent): Element {
    const target = event.currentTarget;
    if (!(target instanceof Element)) {
        throw new Error('platform-bottom-sheet: pointer target must be an element');
    }
    return target;
}

export class PlatformBottomSheet extends PlatformElement {
    static override properties: PropertyDeclarations = {
        ...PlatformElement.properties,
        open: { type: Boolean, reflect: true },
        closing: { type: Boolean, reflect: true },
        snap: { type: String, reflect: true },
        heading: { type: String },
        dismissible: { type: Boolean },
        _sheetId: { state: true },
        _sheetKind: { state: true },
    };

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: none;
            }

            :host([open]),
            :host([closing]) {
                display: block;
                position: fixed;
                inset: 0;
                z-index: var(--platform-bottom-sheet-z-index);
            }

            .scrim {
                position: absolute;
                inset: 0;
                background: var(--platform-bottom-sheet-scrim);
            }

            .panel {
                position: absolute;
                left: 0;
                right: 0;
                bottom: 0;
                max-height: 90dvh;
                display: flex;
                flex-direction: column;
                background: var(--glass-solid-strong);
                border-top: 1px solid var(--glass-border-medium);
                border-radius: var(--platform-bottom-sheet-radius) var(--platform-bottom-sheet-radius) 0 0;
                box-shadow: var(--glass-shadow-strong), var(--glass-inner-glow-medium);
                padding-bottom: max(var(--space-4), env(safe-area-inset-bottom, 0px));
                contain: layout paint style;
                transform: translateY(0);
                transition: transform var(--motion-duration-enter) var(--motion-ease-decelerate);
            }

            .scrim {
                transition: opacity var(--motion-duration-enter) var(--motion-ease-decelerate);
            }

            @starting-style {
                :host([open]) .panel { transform: translateY(100%); }
                :host([open]) .scrim { opacity: 0; }
            }

            :host([closing]) .panel { transform: translateY(100%); }
            :host([closing]) .scrim { opacity: 0; }
            :host([closing]) :is(.scrim, .panel) {
                transition-duration: var(--motion-duration-exit);
                transition-timing-function: var(--motion-ease-accelerate);
                pointer-events: none;
            }

            .panel[data-dragging] { transition: none; }

            :host([snap='half']) .panel {
                /* На низком экране оставляем место для текста и действий под шапкой. */
                max-height: clamp(60dvh, 20rem, 90dvh);
            }

            :host([snap='full']) .panel {
                max-height: 92dvh;
                min-height: 50dvh;
            }

            .drag-handle {
                position: relative;
                display: flex;
                align-items: center;
                justify-content: center;
                padding: var(--space-2) 0 var(--space-1);
                cursor: grab;
                touch-action: none;
                flex-shrink: 0;
            }

            .drag-handle:active {
                cursor: grabbing;
            }

            .drag-handle-bar {
                width: 44px;
                height: 5px;
                border-radius: var(--radius-full);
                background: var(--glass-border-strong);
            }

            .header {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-3);
                padding: var(--space-1) var(--space-5) var(--space-3);
                flex-shrink: 0;
            }

            .heading {
                flex: 1;
                font-size: var(--text-xl);
                font-weight: var(--font-semibold);
                color: var(--text-primary);
                margin: 0;
                letter-spacing: var(--tracking-tight);
            }

            .close-btn {
                width: 32px;
                height: 32px;
                display: flex;
                align-items: center;
                justify-content: center;
                background: var(--glass-tint-medium);
                border: none;
                border-radius: var(--radius-full);
                color: var(--text-secondary);
                cursor: pointer;
                transition:
                    background-color var(--motion-duration-micro) var(--motion-ease-standard),
                    color var(--motion-duration-micro) var(--motion-ease-standard),
                    transform var(--motion-duration-micro) var(--motion-ease-standard);
                flex-shrink: 0;
            }

            .close-btn:hover {
                background: var(--glass-tint-strong);
                color: var(--text-primary);
            }

            .body {
                line-height: var(--leading-normal);
                flex: 1 1 auto;
                min-height: 0;
                overflow-y: auto;
                -webkit-overflow-scrolling: touch;
                padding: 0 var(--space-5) var(--space-4);
            }

            @media (prefers-reduced-motion: reduce) {
                .scrim,
                .panel {
                    transition: none !important;
                }
            }
        `,
    ];

    declare open: boolean;
    declare closing: boolean;
    declare snap: string;
    declare heading: string;
    declare dismissible: boolean;
    declare _sheetId: string | null;
    declare _sheetKind: string | null;
    // Pointer moves change only the transform, never the Lit render tree.
    private _pointerId: number | null = null;
    private _dragStartY = 0;
    private _dragOrigin = 0;
    _panelEl: HTMLElement | null;
    _closeMotionPromise: Promise<void> | null;

    constructor() {
        super();
        this.open = false;
        this.closing = false;
        this.snap = SNAP_HALF;
        this.heading = '';
        this.dismissible = true;
        this._sheetId = null;
        this._sheetKind = null;
        this._panelEl = null;
        trackModalLayer(this, () => {
            if (this.dismissible) this._requestClose();
        });
        this._closeMotionPromise = null;
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (changed.has('open') && this.open) this.style.zIndex = String(nextModalLayerZIndex());
        // Стек снимает панель через remove(). Не возвращаем её в прежнего родителя.
        if ((changed.has('open') || changed.has('closing')) && (this.open || this.closing)
            && this.isConnected && this.parentNode !== document.body) {
            document.body.appendChild(this);
        }
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        this._panelEl = this.renderRoot.querySelector('.panel');
    }

    _onScrimClick(): void {
        if (!this.dismissible) return;
        this._requestClose();
    }

    _onCloseClick(): void {
        this._requestClose();
    }

    _requestClose(): void {
        const payload: { id?: string; kind?: string } = {};
        if (this._sheetId) payload.id = this._sheetId;
        else if (this._sheetKind) payload.kind = this._sheetKind;
        this.dispatch(CoreEvents.UI_BOTTOM_SHEET_CLOSE_REQUESTED, payload);
    }

    async requestPlatformClose(): Promise<void> {
        if (this._closeMotionPromise) {
            return this._closeMotionPromise;
        }
        this.closing = true;
        this.open = false;
        this._endDrag();
        this.requestUpdate();
        this._closeMotionPromise = (async () => {
            await this.updateComplete;
            const scrim = this.shadowRoot?.querySelector('.scrim');
            const panel = this.shadowRoot?.querySelector('.panel');
            await waitForPlatformMotion([panel, scrim]);
        })();
        try {
            await this._closeMotionPromise;
        } finally {
            this._closeMotionPromise = null;
        }
    }

    _onHandlePointerDown(e: PointerEvent): void {
        if (!this.dismissible || !this.open || this._pointerId !== null || !this._panelEl || e.button !== 0) return;
        pointerTarget(e).setPointerCapture(e.pointerId);
        this._pointerId = e.pointerId;
        this._dragStartY = e.clientY;
        // A second gesture can catch the panel while it is still moving.
        this._dragOrigin = new DOMMatrixReadOnly(getComputedStyle(this._panelEl).transform).m42;
        this._panelEl.dataset.dragging = '';
        this._onHandlePointerMove(e);
    }

    _onHandlePointerMove(e: PointerEvent): void {
        if (e.pointerId !== this._pointerId || !this._panelEl) return;
        const offset = Math.max(0, this._dragOrigin + e.clientY - this._dragStartY);
        this._panelEl.style.transform = `translateY(${offset}px)`;
    }

    private _endDrag(): void {
        this._pointerId = null;
        this._panelEl?.removeAttribute('data-dragging');
        this._panelEl?.style.removeProperty('transform');
    }

    _onHandlePointerUp(e: PointerEvent): void {
        if (e.pointerId !== this._pointerId) return;
        if (e.type === 'pointerup' && e.clientY - this._dragStartY >= SWIPE_CLOSE_THRESHOLD_PX) {
            this._pointerId = null;
            this._requestClose();
        } else {
            this._endDrag();
        }
    }

    /**
     * Подклассы перекрывают: возвращают вёрстку тела листа.
     * По умолчанию — слот для отладки/композиции.
     */
    renderBody(): TemplateResult {
        return html`<slot></slot>`;
    }

    /**
     * Подклассы перекрывают: вёрстка кастомного заголовка. По умолчанию — heading + close.
     */
    renderHeader(): TemplateResult {
        const ariaClose = this.t('bottom_sheet.close_aria', null, 'platform');
        return html`
            <div class="header">
                <h2 class="heading">${this.heading}</h2>
                ${this.dismissible
                    ? html`
                        <button
                            type="button"
                            class="close-btn"
                            aria-label=${ariaClose}
                            @click=${this._onCloseClick}
                        >
                            <platform-icon name="close" size="18"></platform-icon>
                        </button>
                    `
                    : ''}
            </div>
        `;
    }

    override render(): TemplateResult {
        const ariaDrag = this.t('bottom_sheet.drag_handle_aria', null, 'platform');
        return html`
            <div class="scrim" @click=${this._onScrimClick}></div>
            <div
                class="panel"
                role="dialog"
                aria-modal="true"
                aria-label=${this.heading || this._sheetKind || 'bottom-sheet'}
            >
                <div
                    class="drag-handle"
                    role="button"
                    aria-label=${ariaDrag}
                    @pointerdown=${this._onHandlePointerDown}
                    @pointermove=${this._onHandlePointerMove}
                    @pointerup=${this._onHandlePointerUp}
                    @pointercancel=${this._onHandlePointerUp}
                    @lostpointercapture=${this._onHandlePointerUp}
                >
                    <span class="drag-handle-bar"></span>
                </div>
                ${this.renderHeader()}
                <div class="body">${this.renderBody()}</div>
            </div>
        `;
    }
}

customElements.define('platform-bottom-sheet', PlatformBottomSheet);
