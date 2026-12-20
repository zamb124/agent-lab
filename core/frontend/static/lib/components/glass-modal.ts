/**
 * При открытии хост переносится в document.body: иначе предки с backdrop-filter
 * ломают position:fixed, модалка встаёт в поток и двигает вёрстку.
 */
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { surfacePressStyles } from '../styles/shared/button.styles.js';
import { PlatformElement } from '../platform-element/index.js';
import { nextModalLayerZIndex, ownsModalDismiss, trackModalLayer } from '../utils/modal-z-stack.js';
import { CoreEvents } from '../events/contract.js';
import { prefersReducedMotion, waitForPlatformMotion } from '../utils/motion.js';
import './platform-icon.js';
import './platform-button.js';

export class GlassModal extends PlatformElement {
    static override properties: PropertyDeclarations = {
        ...PlatformElement.properties,
        open: { type: Boolean, reflect: true },
        closing: { type: Boolean, reflect: true },
        size: { type: String },
        heading: { type: String },
        title: { type: String },
        _modalId: { state: true },
        _modalKind: { state: true },
        _isFullscreen: { type: Boolean, state: true },
        _isDragging: { type: Boolean, state: true },
        _position: { type: Object, state: true },
        _fullscreenMotionActive: { type: Boolean, state: true },
        hideHeaderClose: { type: Boolean },
        headerSavePrimary: { type: Boolean },
        skipEnterMotion: { type: Boolean, reflect: true, attribute: 'skip-enter-motion' },
    };

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: none;
                box-sizing: border-box;
            }

            :host([open]),
            :host([closing]) {
                display: block;
                position: fixed;
                inset: 0;
                width: 100%;
                max-width: none;
                height: 100%;
                max-height: none;
                margin: 0;
                padding: 0;
                border: none;
                z-index: var(--platform-modal-layer-z, var(--z-modal));
            }

            :host([data-portal]) {
                left: 0;
                top: 0;
                right: 0;
                bottom: 0;
            }

            .modal-overlay {
                position: absolute;
                inset: 0;
                padding: max(var(--space-3), env(safe-area-inset-top, 0px))
                    max(var(--space-3), env(safe-area-inset-right, 0px))
                    max(var(--space-3), env(safe-area-inset-bottom, 0px))
                    max(var(--space-3), env(safe-area-inset-left, 0px));
                box-sizing: border-box;
                transition: opacity var(--modal-overlay-duration) var(--modal-enter-easing);
            }

            :host([closing]) .modal-overlay {
                opacity: 0;
                transition: opacity var(--modal-overlay-exit-duration) var(--modal-exit-easing);
                pointer-events: none;
            }

            .modal-scrim {
                position: absolute;
                inset: 0;
                z-index: 0;
                background: var(--modal-scrim);
            }

            .modal {
                position: absolute;
                --panel-shift-y: -50%;
                left: var(--drag-left, 50%);
                top: var(--drag-top, 50%);
                z-index: 1;
                width: 90%;
                max-width: var(--modal-width, min(500px, 100%));
                max-height: min(90vh, 100dvh);
                display: flex;
                flex-direction: column;
                overflow: hidden;
                min-height: 0;
                border-radius: var(--radius-xl);
                padding: 0;
                box-sizing: border-box;

                --modal-content-inset: var(--space-2);
                --modal-content-radius: var(--radius-xl);

                background: var(--bg-elevated);
                border: 1px solid var(--border-default);

                box-shadow: var(--glass-shadow-strong);

                transform: translate(-50%, var(--panel-shift-y));
                contain: layout paint style;
            }

            /* Reverse an interrupted entrance from its current position. */
            :host([open]:not([skip-enter-motion])) .modal {
                transition: transform var(--modal-panel-duration) var(--modal-enter-easing);
            }

            @starting-style {
                :host([open]:not([skip-enter-motion])) .modal-overlay { opacity: 0; }
                :host([open]:not([skip-enter-motion])) .modal {
                    transform: translate(-50%, calc(var(--panel-shift-y) + var(--motion-enter-offset-y))) scale(0.98);
                }
            }

            :host([closing]) .modal {
                transform: translate(-50%, calc(var(--panel-shift-y) + var(--motion-exit-offset-y))) scale(0.98);
                transition: transform var(--modal-panel-exit-duration) var(--modal-exit-easing);
            }

            @keyframes glassModalResize {
                from {
                    transform: translate(-50%, var(--panel-shift-y))
                        translate3d(var(--modal-flip-x), var(--modal-flip-y), 0)
                        scale(var(--modal-flip-scale-x), var(--modal-flip-scale-y));
                }
                to { transform: translate(-50%, var(--panel-shift-y)); }
            }

            :host([open]) .modal.fullscreen-morph {
                animation: glassModalResize var(--motion-duration-layout) var(--motion-ease-emphasized);
                transform-origin: center;
            }

            :host([open]) .modal.dragging {
                transition: none;
                user-select: none;
            }

            .modal.sm { max-width: var(--modal-width, min(400px, 100%)); }
            .modal.md { max-width: var(--modal-width, min(500px, 100%)); }
            .modal.lg { max-width: var(--modal-width, min(640px, 100%)); }
            .modal.xl { max-width: var(--modal-width, min(900px, 100%)); }
            .modal.full {
                width: min(95vw, 100% - 2rem);
                max-width: min(95vw, 100% - 2rem);
                height: min(90vh, 100dvh - 2rem);
                max-height: min(95vh, 100dvh - 2rem);
            }

            .modal.fullscreen {
                width: min(96vw, 100vw - 1.5rem);
                max-width: min(96vw, 100vw - 1.5rem);
                height: min(94vh, 100dvh - 1.5rem);
                max-height: min(94vh, 100dvh - 1.5rem);
                border-radius: var(--radius-lg);
                --modal-content-radius: var(--radius-lg);
            }

            .modal-header {
                position: relative;
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-3);
                padding: var(--space-4) var(--space-6) 0;
                z-index: 2;
                cursor: grab;
                user-select: none;
                flex-shrink: 0;
                align-self: stretch;
            }

            .modal-header:active {
                cursor: grabbing;
            }

            .modal-title {
                flex: 1;
                min-width: 0;
                font-size: var(--text-xl);
                font-weight: var(--font-semibold);
                color: var(--text-primary);
                margin: 0;
                letter-spacing: var(--tracking-tight);
                white-space: normal;
                overflow-wrap: anywhere;
                text-wrap: balance;
            }

            .modal-title > .modal-subtitle {
                display: block;
                margin-block-start: var(--space-1);
                font-size: var(--text-sm);
                font-weight: var(--font-normal);
                line-height: var(--leading-normal);
                letter-spacing: normal;
                color: var(--text-secondary);
            }

            @media (max-width: 640px) {
                .modal-header:has(> .header-buttons > platform-modal-search-field[layout="header"]) {
                    flex-wrap: wrap;
                    gap: var(--space-2);
                }
                .header-buttons:has(> platform-modal-search-field[layout="header"]) {
                    display: contents;
                }
                .header-buttons > platform-modal-search-field[layout="header"] {
                    order: 1;
                    flex: 1 0 100%;
                    min-width: 0;
                    max-width: 100%;
                }
            }

            .header-buttons {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                flex-shrink: 0;
            }

            .header-btn {
                -webkit-tap-highlight-color: transparent;
                width: var(--control-height-compact);
                height: var(--control-height-compact);
                display: flex;
                align-items: center;
                justify-content: center;
                background: var(--glass-tint-medium);
                border: none;
                border-radius: var(--radius-full);
                color: var(--text-secondary);
                font-size: var(--text-sm);
                cursor: pointer;
                transition: var(--motion-transition-interactive);
                flex-shrink: 0;
            }

            @media (max-width: 767px), (pointer: coarse), (hover: none) {
                .header-btn {
                    width: var(--control-height);
                    height: var(--control-height);
                }
            }

            @media (pointer: coarse), (hover: none) {
                .header-btn {
                    min-width: var(--control-min-tap-target);
                    min-height: var(--control-min-tap-target);
                }
            }
            .header-btn platform-icon { display: flex; }
            .header-btn.header-save-btn--primary {
                background: var(--platform-btn-primary-bg);
                color: var(--platform-btn-primary-text);
                box-shadow: var(--platform-btn-edge);
            }
            @media (hover: hover) and (pointer: fine) {
                .header-btn:enabled:hover {
                    background-color: var(--glass-tint-strong);
                    color: var(--text-primary);
                }
                .header-btn.header-save-btn--primary:enabled:hover {
                    background-color: var(--platform-btn-primary-bg-hover);
                    color: var(--platform-btn-primary-text);
                }
            }
            .header-btn:enabled:active { ${surfacePressStyles} }
            .header-btn:focus-visible { outline: var(--focus-outline); outline-offset: -2px; }
            @media (forced-colors: active) {
                .header-btn:enabled:active { outline: 2px solid Highlight; }
            }
            .header-btn:disabled {
                opacity: var(--opacity-disabled);
                cursor: not-allowed;
            }

            .modal-content {
                position: relative;
                color: var(--text-primary);
                z-index: 2;
                flex: 1 1 auto;
                min-height: 0;
                min-width: 0;
                overflow-y: auto;
                overflow-x: hidden;
                overscroll-behavior: contain;
                -webkit-overflow-scrolling: touch;
                padding: var(--space-4);
                margin: 0 var(--modal-content-inset) var(--modal-content-inset);
                border-radius: var(--modal-content-radius);
                contain: paint style;
                isolation: isolate;
            }

            /* В невысоком окне тело прокручивается между шапкой и кнопками.
               Минимальная высота нужна только при достаточном месте. */
            @media (width > 480px) and (height > 560px) {
                .modal.sm .modal-content {
                    min-block-size: var(--modal-body-min-block-size, var(--platform-modal-sm-body-min-block-size));
                }

                .modal.md .modal-content {
                    min-block-size: var(--modal-body-min-block-size, var(--platform-modal-md-body-min-block-size));
                }

                .modal.lg .modal-content {
                    min-block-size: var(--modal-body-min-block-size, var(--platform-modal-lg-body-min-block-size));
                }

                .modal.xl .modal-content {
                    min-block-size: var(--modal-body-min-block-size, var(--platform-modal-xl-body-min-block-size));
                }
            }

            .modal.fullscreen .modal-content,
            .modal.full .modal-content {
                flex: 1;
                min-height: 0;
                height: auto;
                max-height: none;
            }

            .modal.fullscreen .modal-content:has(.graph-modal-body),
            .modal.full .modal-content:has(.graph-modal-body) {
                display: flex;
                flex-direction: column;
                overflow: hidden;
                margin: 0;
                border-radius: 0;
            }

            .modal-actions {
                position: relative;
                display: flex;
                gap: var(--space-3);
                padding: var(--space-4);
                padding-top: 0;
                z-index: 2;
                flex-shrink: 0;
                align-self: stretch;
                margin-left: var(--modal-content-inset);
                margin-right: var(--modal-content-inset);
            }

            .modal-actions:has(> platform-button) {
                flex-flow: row wrap;
                justify-content: flex-end;
                gap: var(--space-2);
            }

            .modal-actions > .form-actions {
                width: 100%;
                flex-wrap: wrap;
                margin-top: 0;
                padding-top: var(--space-4);
            }

            .modal-actions:empty,
            .modal-actions:has(> slot[name="actions"]:only-child:not([data-populated])) {
                display: none;
            }

            ::slotted([slot="actions"]) {
                display: flex;
                gap: var(--space-3);
                width: 100%;
            }

            @media (max-width: 768px) {
                .modal-overlay:has(.modal.fullscreen) {
                    padding: 0;
                }

                .modal {
                    width: 95%;
                    border-radius: var(--radius-2xl);
                }

                .modal.full {
                    width: min(95vw, 100% - 1rem);
                    max-width: min(95vw, 100% - 1rem);
                    height: min(92vh, 100dvh - 1rem);
                    max-height: min(92vh, 100dvh - 1rem);
                }

                .modal.fullscreen {
                    width: 100%;
                    max-width: 100%;
                    height: var(--app-vh, 100dvh);
                    max-height: var(--app-vh, 100dvh);
                    border-radius: 0;
                    margin: 0;
                }

                .modal.fullscreen .modal-header {
                    padding: max(var(--space-3), var(--platform-safe-top))
                        max(var(--space-3), var(--platform-safe-right)) 0
                        max(var(--space-3), var(--platform-safe-left));
                }

                .modal.fullscreen .modal-content {
                    padding: var(--space-3)
                        max(var(--space-3), var(--platform-safe-right))
                        var(--space-3)
                        max(var(--space-3), var(--platform-safe-left));
                }

                .modal.fullscreen .modal-actions {
                    padding: 0 max(var(--space-3), var(--platform-safe-right))
                        max(var(--space-3), var(--platform-safe-bottom))
                        max(var(--space-3), var(--platform-safe-left));
                }

                .modal-header {
                    padding: var(--space-3) var(--space-5) 0;
                }

                .modal-content {
                    padding: var(--space-3);
                }

                .modal-actions {
                    padding: var(--space-3);
                    padding-top: 0;
                }
            }

            @media (max-width: 480px) {
                .modal:not(.fullscreen) {
                    --panel-shift-y: -100%;
                    --modal-width: 100%;
                    left: 50%;
                    top: 100%;
                    width: 100%;
                    max-width: 100%;
                    max-height: calc(var(--app-vh, 100dvh) - max(var(--space-3), var(--platform-safe-top)));
                    border-radius: var(--platform-bottom-sheet-radius) var(--platform-bottom-sheet-radius) 0 0;
                    padding-bottom: var(--platform-safe-bottom);
                    transform-origin: bottom center;
                }

                .header-buttons {
                    gap: var(--space-1);
                    flex-wrap: wrap;
                    justify-content: flex-end;
                    max-width: 100%;
                }

                .modal.fullscreen {
                    border-radius: 0;
                }

                .modal-header {
                    padding: var(--space-2) var(--space-2) 0 var(--space-4);
                    gap: var(--space-2);
                    cursor: default;
                    flex-wrap: wrap;
                    justify-content: flex-end;
                }

                .modal-title {
                    flex: 1 1 6rem;
                    line-height: 1.25;
                    font-size: var(--text-lg);
                }

                .modal.fullscreen .modal-header {
                    padding: max(var(--space-2), var(--platform-safe-top))
                        max(var(--space-2), var(--platform-safe-right)) 0
                        max(var(--space-2), var(--platform-safe-left));
                }

                .modal-content {
                    padding: var(--space-2);
                }

                .modal.fullscreen .modal-content {
                    padding: var(--space-2) max(var(--space-2), var(--platform-safe-right)) var(--space-2)
                        max(var(--space-2), var(--platform-safe-left));
                }

                .modal-actions {
                    padding: 0 var(--space-2) var(--space-2);
                }

                .modal-actions > .form-actions {
                    padding-top: var(--space-2);
                }

                .modal-actions:not(:has(> platform-button)) {
                    flex-direction: column;
                }

                .modal.fullscreen .modal-actions {
                    padding: 0 max(var(--space-2), var(--platform-safe-right))
                        max(var(--space-2), var(--platform-safe-bottom))
                        max(var(--space-2), var(--platform-safe-left));
                }

            }

            @media (prefers-reduced-motion: reduce) {
                .modal-overlay, .modal {
                    animation: none !important;
                    transition: none !important;
                }
            }
        `,
    ];

    declare open: boolean;
    declare closing: boolean;
    declare size: string;
    declare heading: string;
    declare title: string;
    declare hideHeaderClose: boolean;
    declare headerSavePrimary: boolean;
    declare skipEnterMotion: boolean;
    declare _modalId: string | null;
    declare _modalKind: string | null;
    declare _isFullscreen: boolean;
    declare _isDragging: boolean;
    declare _position: { x: number | null; y: number | null };
    declare _fullscreenMotionActive: boolean;

    private _drag: {
        panel: HTMLElement;
        rect: DOMRect;
        startX: number;
        startY: number;
        dx: number;
        dy: number;
    } | null = null;
    private _dragUnsubs: Array<() => void> = [];
    _boundMouseMove: (e: MouseEvent) => void;
    _boundMouseUp: () => void;
    _portalRestoreParent: ParentNode | null;
    _portalRestoreNext: ChildNode | null;
    _portalRestoreFallbackTimer: ReturnType<typeof setTimeout> | null;
    _closeMotionPromise: Promise<void> | null;
    _fullscreenMotionPromise: Promise<void> | null;

    constructor() {
        super();
        this.open = false;
        this.closing = false;
        this.size = 'md';
        this.heading = '';
        this.title = '';
        this._modalId = null;
        this._modalKind = null;
        this._isFullscreen = false;
        this._isDragging = false;
        this._fullscreenMotionActive = false;
        this._position = { x: null, y: null };
        this._boundMouseMove = this._handleMouseMove.bind(this);
        this._boundMouseUp = this._handleMouseUp.bind(this);
        trackModalLayer(this, () => this.dismissTopLayer(), 'dialog');
        this._portalRestoreParent = null;
        this._portalRestoreNext = null;
        this._portalRestoreFallbackTimer = null;
        this._closeMotionPromise = null;
        this._fullscreenMotionPromise = null;
    }

    /**
     * Закрытие = dispatch UI_MODAL_CLOSE с _modalId. Reducer снимет элемент со стека,
     * platform-modal-stack переведёт узел в closing, дождётся CSS exit-motion и
     * затем dispatch'ит UI_MODAL_CLOSED. Любая прямая мутация this.open=false
     * запрещена: source of truth — state.modals.stack.
     */
    close(): void {
        if (!this._modalId) {
            throw new Error(
                'GlassModal.close: _modalId is empty. Modals must be opened via dispatch(UI_MODAL_OPEN, { kind, props }) — direct mounting запрещён.',
            );
        }
        this.dispatch(CoreEvents.UI_MODAL_CLOSE, { id: this._modalId });
    }

    /** Escape and platform Back have a single owner, including an inline subview. */
    protected dismissTopLayer(): void {
        this.close();
    }

    /** Свёрнутое окно может оставаться на экране без блокировки рабочего пространства. */
    get capturesModalInput(): boolean {
        return true;
    }

    async requestPlatformClose(): Promise<void> {
        if (this._closeMotionPromise) {
            return this._closeMotionPromise;
        }
        this.closing = true;
        this.open = false;
        this._fullscreenMotionActive = false;
        this._handleMouseUp();
        this.requestUpdate();
        this._closeMotionPromise = (async () => {
            await this.updateComplete;
            const overlay = this.shadowRoot?.querySelector('.modal-overlay');
            const modal = this.shadowRoot?.querySelector('.modal');
            await waitForPlatformMotion([this, modal, overlay]);
        })();
        try {
            await this._closeMotionPromise;
        } finally {
            this._closeMotionPromise = null;
        }
    }

    toggleFullscreen(): Promise<void> | undefined {
        if (this._fullscreenMotionPromise) {
            return this._fullscreenMotionPromise;
        }
        this._fullscreenMotionPromise = this._toggleFullscreenWithMotion().finally(() => {
            this._fullscreenMotionPromise = null;
        });
        return this._fullscreenMotionPromise;
    }

    async _toggleFullscreenWithMotion(): Promise<void> {
        const modal = this.shadowRoot?.querySelector<HTMLElement>('.modal');
        const shouldAnimate = Boolean(
            modal
            && this.open
            && !this.closing
            && !this._isDragging
            && !prefersReducedMotion(),
        );

        if (!shouldAnimate) {
            this._isFullscreen = !this._isFullscreen;
            if (this._isFullscreen) {
                this._position = { x: null, y: null };
            }
            return;
        }

        if (!modal) {
            throw new Error('glass-modal: modal element missing');
        }
        const first = modal.getBoundingClientRect();
        this._isFullscreen = !this._isFullscreen;
        if (this._isFullscreen) {
            this._position = { x: null, y: null };
        }
        // Measure the destination without a competing entry transition.
        modal.style.transition = 'none';
        await this.updateComplete;

        const nextModal = this.shadowRoot?.querySelector('.modal');
        if (!nextModal) {
            return;
        }
        const last = nextModal.getBoundingClientRect();
        modal.style.removeProperty('transition');
        if (this.closing || !this.open) return;
        if (first.width <= 0 || first.height <= 0 || last.width <= 0 || last.height <= 0) {
            return;
        }

        const firstCenterX = first.left + first.width / 2;
        const firstCenterY = first.top + first.height / 2;
        const lastCenterX = last.left + last.width / 2;
        const lastCenterY = last.top + last.height / 2;
        const dx = firstCenterX - lastCenterX;
        const dy = firstCenterY - lastCenterY;
        const scaleX = first.width / last.width;
        const scaleY = first.height / last.height;
        const nearIdentity =
            Math.abs(dx) < 0.5
            && Math.abs(dy) < 0.5
            && Math.abs(scaleX - 1) < 0.002
            && Math.abs(scaleY - 1) < 0.002;
        if (nearIdentity) {
            return;
        }

        this.style.setProperty('--modal-flip-x', `${dx}px`);
        this.style.setProperty('--modal-flip-y', `${dy}px`);
        this.style.setProperty('--modal-flip-scale-x', String(scaleX));
        this.style.setProperty('--modal-flip-scale-y', String(scaleY));
        this._fullscreenMotionActive = true;
        await this.updateComplete;
        await waitForPlatformMotion(nextModal);

        this._fullscreenMotionActive = false;
        this.style.removeProperty('--modal-flip-x');
        this.style.removeProperty('--modal-flip-y');
        this.style.removeProperty('--modal-flip-scale-x');
        this.style.removeProperty('--modal-flip-scale-y');
        this.requestUpdate();
    }

    _handleOverlayClick(e: MouseEvent): void {
        if (e.target === e.currentTarget && ownsModalDismiss(this)) {
            this.close();
        }
    }

    protected get dragTarget(): HTMLElement | null {
        return this.renderRoot.querySelector<HTMLElement>('.modal');
    }

    _handleMouseDown(e: MouseEvent): void {
        if (this._isFullscreen || window.matchMedia('(max-width: 480px)').matches) return;
        if (e.button !== 0) {
            return;
        }
        for (const node of e.composedPath()) {
            if (node === this.shadowRoot || node === this) {
                break;
            }
            if (node instanceof HTMLElement) {
                const tag = node.tagName;
                if (
                    tag === 'BUTTON' ||
                    tag === 'INPUT' ||
                    tag === 'TEXTAREA' ||
                    tag === 'SELECT' ||
                    tag === 'A' ||
                    node.getAttribute('role') === 'button'
                ) {
                    return;
                }
            }
        }

        const panel = this.dragTarget;
        if (!panel || this._drag || this._fullscreenMotionActive) return;

        this._drag = {
            panel, rect: panel.getBoundingClientRect(),
            startX: e.clientX, startY: e.clientY,
            dx: 0, dy: 0,
        };
        this._isDragging = true;
        this._dragUnsubs = [
            this.useDomEvent(document, 'mousemove', this._boundMouseMove),
            this.useDomEvent(document, 'mouseup', this._boundMouseUp),
            this.useDomEvent(window, 'blur', this._boundMouseUp),
        ];
    }

    protected get dragViewportMargin(): number | null { return null; }

    _handleMouseMove(e: MouseEvent): void {
        const drag = this._drag;
        if (!drag) return;
        /*
         * mouseup может не дойти до document (отпуск за краем окна, над iframe,
         * после blur). Без проверки buttons drag «застревает»: панель следует за
         * курсором и клики не попадают по кнопкам. Отпущенная кнопка = конец жеста.
         */
        if ((e.buttons & 1) === 0) {
            this._handleMouseUp();
            return;
        }

        const margin = this.dragViewportMargin;
        drag.dx = e.clientX - drag.startX;
        drag.dy = e.clientY - drag.startY;
        if (margin !== null) {
            drag.dx = Math.max(margin - drag.rect.left, Math.min(innerWidth - margin - drag.rect.right, drag.dx));
            drag.dy = Math.max(margin - drag.rect.top, Math.min(innerHeight - margin - drag.rect.bottom, drag.dy));
        }
        // Keep layout and the Lit subtree stable until the button is released.
        drag.panel.style.translate = `${drag.dx}px ${drag.dy}px`;
    }

    _handleMouseUp(): void {
        const drag = this._drag;
        if (drag) {
            drag.panel.style.removeProperty('translate');
            if (drag.dx || drag.dy) {
                this._position = {
                    x: drag.rect.left + drag.rect.width / 2 + drag.dx,
                    y: drag.rect.top + drag.rect.height / 2 + drag.dy,
                };
            }
            this._drag = null;
        }
        this._isDragging = false;
        for (const unsub of this._dragUnsubs) {
            unsub();
        }
        this._dragUnsubs = [];
    }

    override willUpdate(changedProperties: PropertyValues<this>): void {
        super.willUpdate(changedProperties);
        if ((changedProperties.has('open') || changedProperties.has('closing')) && (this.open || this.closing)) {
            this._clearPortalCloseHooks();
            const z = this.style.getPropertyValue('--platform-modal-layer-z').trim();
            if (!z) {
                this.style.setProperty(
                    '--platform-modal-layer-z',
                    String(nextModalLayerZIndex()),
                );
            }
            this._attachPortalToBody();
        }
    }

    override async getUpdateComplete(): Promise<boolean> {
        const complete = await super.getUpdateComplete();
        if (this.open || this.closing) {
            this._attachPortalToBody();
        } else if (this.parentNode === document.body) {
            this._schedulePortalRestoreAfterCloseAnimation();
        }
        return complete;
    }

    _clearPortalCloseHooks(): void {
        if (this._portalRestoreFallbackTimer !== null) {
            clearTimeout(this._portalRestoreFallbackTimer);
            this._portalRestoreFallbackTimer = null;
        }
    }

    _attachPortalToBody(): void {
        if ((!this.open && !this.closing) || this.parentNode === document.body) {
            if (this.parentNode === document.body) {
                this.setAttribute('data-portal', '');
            }
            return;
        }
        this._portalRestoreParent = this.parentNode;
        this._portalRestoreNext = this.nextSibling;
        document.body.appendChild(this);
        this.setAttribute('data-portal', '');
    }

    _schedulePortalRestoreAfterCloseAnimation(): void {
        this._clearPortalCloseHooks();
        const restore = () => {
            if (!this.open && !this.closing && this.parentNode === document.body) {
                this._restorePortalToOriginalParent();
            }
        };
        requestAnimationFrame(() => {
            requestAnimationFrame(restore);
        });
        this._portalRestoreFallbackTimer = setTimeout(() => {
            this._portalRestoreFallbackTimer = null;
            restore();
        }, 500);
    }

    _restorePortalToOriginalParent(): void {
        if (this.open || this.closing) {
            return;
        }
        if (this.parentNode !== document.body) {
            this._portalRestoreParent = null;
            this._portalRestoreNext = null;
            this.removeAttribute('data-portal');
            return;
        }
        const parent = this._portalRestoreParent;
        if (!parent || !parent.isConnected) {
            this._portalRestoreParent = null;
            this._portalRestoreNext = null;
            this.removeAttribute('data-portal');
            return;
        }
        const next = this._portalRestoreNext;
        if (next && next.parentNode === parent) {
            parent.insertBefore(this, next);
        } else {
            parent.appendChild(this);
        }
        this._portalRestoreParent = null;
        this._portalRestoreNext = null;
        this.removeAttribute('data-portal');
    }

    override disconnectedCallback(): void {
        super.disconnectedCallback();
        this._clearPortalCloseHooks();
        if (this._drag) this._handleMouseUp();
        if (this.parentNode === document.body && this._portalRestoreParent?.isConnected) {
            this._restorePortalToOriginalParent();
        }
    }

    renderHeader(): unknown {
        return this.heading.length > 0 ? this.heading : this.title;
    }

    renderHeaderActions(): unknown {
        return '';
    }

    protected get saveInFooter(): boolean { return false; }

    renderSaveHeaderButton(): TemplateResult | string {
        return html``;
    }

    _renderHeaderSaveIcon(options: { onClick: () => void; disabled?: boolean; title: string }): TemplateResult {
        const { onClick, disabled = false, title } = options;
        if (!title) {
            throw new Error('GlassModal._renderHeaderSaveIcon: title is required');
        }
        if (this.saveInFooter) {
            return html`<platform-button variant="primary" ?disabled=${disabled} @click=${onClick}>
                ${title}
            </platform-button>`;
        }
        const saveClass = this.headerSavePrimary ? 'header-save-btn--primary' : '';
        return html`
            <button
                type="button"
                class="header-btn header-save-btn ${saveClass}"
                title=${title}
                aria-label=${title}
                ?disabled=${disabled}
                @click=${onClick}
            >
                <platform-icon name="save" size="16"></platform-icon>
            </button>
        `;
    }

    renderBody(): unknown {
        return html`<slot name="content"></slot>`;
    }

    renderFooter(): unknown {
        return html`<slot name="actions" @slotchange=${(event: Event) => {
            const slot = event.currentTarget as HTMLSlotElement;
            slot.toggleAttribute('data-populated', slot.assignedElements().length > 0);
        }}></slot>`;
    }

    _getModalStyle(): string {
        if (this._position.x !== null && this._position.y !== null && !this._isFullscreen) {
            return `--drag-left: ${this._position.x}px; --drag-top: ${this._position.y}px;`;
        }
        return '';
    }

    override render(): TemplateResult {
        const modalClasses = [
            'modal',
            this.size,
            this._isFullscreen ? 'fullscreen' : '',
            this._isDragging ? 'dragging' : '',
            this._fullscreenMotionActive ? 'fullscreen-morph' : '',
        ].filter(Boolean).join(' ');

        const tm = (key: string): string => (this.t(key) || key);
        return html`
            <div class="modal-overlay" @click=${this._handleOverlayClick}>
                <div class="modal-scrim" aria-hidden="true" @click=${this._handleOverlayClick}></div>
                <div
                    class="${modalClasses}"
                    role="dialog"
                    aria-modal=${this.capturesModalInput ? "true" : "false"}
                    aria-labelledby="modal-title"
                    tabindex="-1"
                    style="${this._getModalStyle()}"
                    @click=${(e: Event) => e.stopPropagation()}
                >
                    <div class="modal-header" @mousedown=${this._handleMouseDown}>
                        <h2 class="modal-title" id="modal-title">${this.renderHeader()}</h2>
                        <div class="header-buttons">
                            ${this.renderHeaderActions()}
                            ${this.saveInFooter ? '' : this.renderSaveHeaderButton()}
                            <button
                                class="header-btn fullscreen-btn"
                                @click=${this.toggleFullscreen}
                                title="${this._isFullscreen ? tm('modal.fullscreen_exit') : tm('modal.fullscreen_enter')}"
                            >
                                <platform-icon
                                    name="${this._isFullscreen ? 'collapse' : 'maximize'}"
                                    size="16"
                                ></platform-icon>
                            </button>
                            ${this.hideHeaderClose
                                ? ''
                                : html`
                                      <button
                                          class="header-btn"
                                          @click=${() => this.close()}
                                          title=${tm('modal.close')}
                                      >
                                          <platform-icon name="close" size="16"></platform-icon>
                                      </button>
                                  `}
                        </div>
                    </div>

                    <div class="modal-content">
                        ${this.renderBody()}
                    </div>

                    <div class="modal-actions">
                        ${this.renderFooter()}
                    </div>
                </div>
            </div>
        `;
    }
}

customElements.define('glass-modal', GlassModal);

export { GlassModal as PlatformModal };
