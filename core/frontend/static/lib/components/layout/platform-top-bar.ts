/**
 * platform-top-bar — единая мобильная верхняя полоса (mobile shell 2026).
 *
 * Видна только на `max-width: 767px`. На десктопе хост `display: none`.
 *
 * Структура (слоты):
 *   <left>   — back-кнопка (по умолчанию), либо аватар сервиса; кастомизация через slot="left"
 *   <center> — title (по умолчанию из state.router.routes[routeKey].titleKey + t());
 *              кастомизация через slot="center" (workspace pill, breadcrumbs)
 *   <right>  — actions страницы / уведомления; slot="right"
 *
 * Источник правды для title — `state.router.routes`:
 *   { key, path, parent?, titleKey? }
 *
 * Если у текущего routeKey есть parent — отображается кнопка back (history.back()).
 *
 * Свайп от левого края (>20px) → history.back() (как видимая альтернатива дублирующая жест).
 */

import { MOBILE_MAX_WIDTH_PX } from '../../utils/viewport-breakpoints.js';
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../../platform-element/index.js';
import type { RouterRoute } from '../../events/reducers/router.js';
import type { SelectController } from '../../events/select-controller.js';
import '../platform-icon.js';
import { surfaceActionStyles } from '../../styles/shared/button.styles.js';
import { observeModalLayers } from '../../utils/modal-z-stack.js';

const EDGE_SWIPE_START_X = 20;
const EDGE_SWIPE_TRIGGER_DX = 60;

export class PlatformTopBar extends PlatformElement {
    static override properties: PropertyDeclarations = {
        /** Кастомный titleKey. Если не задан — берётся из state.router.routes. */
        titleKey: { type: String, attribute: 'title-key' },
        /** Прямой текст заголовка (если не нужен i18n). */
        titleText: { type: String, attribute: 'title-text' },
        /** Имя namespace для t(titleKey) — по умолчанию i18n namespace по умолчанию сервиса. */
        titleNamespace: { type: String, attribute: 'title-namespace' },
        /** Скрыть кнопку back (для root-страниц). По умолчанию авто-определение по parent. */
        hideBack: { type: Boolean, attribute: 'hide-back' },
        /** Свернуть в один title без правых actions (для просмотра). */
        compact: { type: Boolean, reflect: true },
        _routeKey: { state: true },
        _routes: { state: true },
    };
    declare titleKey: string;
    declare titleText: string;
    declare titleNamespace: string;
    declare hideBack: boolean;
    declare compact: boolean;
    declare _routeKey: string | null;
    declare _routes: readonly RouterRoute[];

    private _routerSelect: SelectController<{ routeKey: string | null; routes: readonly RouterRoute[] }>;
    private _edgeStart: Touch | null = null;
    private _stopObserving?: () => void;
    private _layerOpen = false;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        surfaceActionStyles,
        css`
            :host {
                display: none;
            }

            @media (max-width: ${MOBILE_MAX_WIDTH_PX}px) {
                :host {
                    display: block;
                    position: sticky;
                    top: 0;
                    z-index: var(--platform-top-bar-z-index);
                    background: var(--glass-solid-strong);
                    border-bottom: 1px solid var(--glass-border-subtle);
                    padding: var(--space-2) var(--space-3);
                    box-sizing: border-box;
                }
            }

            .bar {
                display: grid;
                grid-template-columns: auto 1fr auto;
                align-items: center;
                gap: var(--space-2);
                min-height: var(--platform-top-bar-height);
            }

            .slot-left,
            .slot-right {
                display: flex;
                align-items: center;
                gap: var(--space-1);
                min-width: var(--toolbar-action-height);
            }

            .slot-center {
                min-width: 0;
                display: flex;
                align-items: center;
                justify-content: center;
                gap: var(--space-2);
            }

            .title {
                font-size: var(--text-base);
                font-weight: var(--font-semibold);
                color: var(--text-primary);
                margin: 0;
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
                letter-spacing: var(--tracking-tight);
            }

            .icon-btn {
                width: var(--toolbar-action-height);
                height: var(--toolbar-action-height);
                display: flex;
                align-items: center;
                justify-content: center;
                background: var(--glass-tint-medium);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-full);
                color: var(--text-primary);
                cursor: pointer;
                transition: var(--motion-transition-colors);
                flex-shrink: 0;
                box-shadow: var(--platform-btn-edge);
                --_surface-hover: var(--glass-tint-strong);
            }
        `,
    ];

    constructor() {
        super();
        this.titleKey = '';
        this.titleText = '';
        this.titleNamespace = '';
        this.hideBack = false;
        this.compact = false;
        this._routeKey = null;
        this._routes = [];
        this._routerSelect = this.select((s) => ({
            routeKey: s.router.routeKey,
            routes: s.router.routes,
        }));
    }

    override connectedCallback(): void {
        super.connectedCallback();
        const doc = this.ownerDocument;
        this._stopObserving = observeModalLayers(doc, open => {
            this._layerOpen = open;
            if (open) this._edgeStart = null;
        });
        this.useDomEvent(doc, 'touchstart', this._onTouchStart, { passive: true });
        this.useDomEvent(doc, 'touchmove', this._onTouchMove, { passive: true });
        this.useDomEvent(doc, 'touchend', this._onTouchEnd, { passive: true });
        this.useDomEvent(doc, 'touchcancel', this._cancelTouch, { passive: true });
    }

    override disconnectedCallback(): void {
        this._stopObserving?.();
        this._cancelTouch();
        super.disconnectedCallback();
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate && super.willUpdate(changed);
        const v = this._routerSelect ? this._routerSelect.value : null;
        if (v) {
            if (this._routeKey !== v.routeKey) this._cancelTouch();
            this._routeKey = v.routeKey;
            this._routes = Array.isArray(v.routes) ? v.routes : [];
        }
    }

    _findRoute(key: string | null): RouterRoute | null {
        if (!key) return null;
        for (const r of this._routes) {
            if (r && r.key === key) return r;
        }
        return null;
    }

    _hasParent(): boolean {
        const r = this._findRoute(this._routeKey);
        return Boolean(r && typeof r.parent === 'string' && r.parent.length > 0);
    }

    _resolveTitle(): string {
        if (typeof this.titleText === 'string' && this.titleText.length > 0) {
            return this.titleText;
        }
        const key = this.titleKey || (() => {
            const r = this._findRoute(this._routeKey);
            return r && typeof r.titleKey === 'string' ? r.titleKey : '';
        })();
        if (!key) return '';
        const ns = this.titleNamespace.length === 0 ? undefined : this.titleNamespace;
        return this.t(key, null, ns);
    }

    _onBackClick(): void {
        if (typeof history !== 'undefined' && history.length > 1) {
            history.back();
        }
    }

    private readonly _cancelTouch = (): void => { this._edgeStart = null; };

    private readonly _onTouchStart = (event: TouchEvent): void => {
        const touch = event.touches.length === 1 ? event.touches.item(0) : null;
        this._edgeStart = touch && touch.clientX <= EDGE_SWIPE_START_X && !event.defaultPrevented
            && !this._layerOpen && !this.hideBack && this._hasParent() && this.getClientRects().length
            ? touch : null;
    };

    private readonly _onTouchMove = (event: TouchEvent): void => {
        const start = this._edgeStart;
        if (!start) return;
        const touch = event.touches.item(0);
        if (!touch || touch.identifier !== start.identifier || event.touches.length !== 1
            || Math.abs(touch.clientY - start.clientY) > 40) this._cancelTouch();
    };

    private readonly _onTouchEnd = (event: TouchEvent): void => {
        const start = this._edgeStart;
        this._cancelTouch();
        if (!start || event.defaultPrevented || this.hideBack || !this._hasParent()) return;
        const end = event.changedTouches.item(0);
        if (end && end.identifier === start.identifier && Math.abs(end.clientY - start.clientY) <= 40
            && end.clientX - start.clientX >= EDGE_SWIPE_TRIGGER_DX) this._onBackClick();
    };

    _renderLeft(): TemplateResult {
        const hasSlot = this.querySelector('[slot="left"]');
        if (hasSlot) {
            return html`<slot name="left"></slot>`;
        }
        const showBack = this._hasParent() && !this.hideBack;
        if (!showBack) return html`<span aria-hidden="true"></span>`;
        const aria = this.t('top_bar.back_aria', null, 'platform');
        return html`
            <button
                type="button"
                class="icon-btn surface-action"
                aria-label=${aria}
                @click=${this._onBackClick}
            >
                <platform-icon name="chevron-left" size="20"></platform-icon>
            </button>
        `;
    }

    _renderCenter(): TemplateResult {
        const hasSlot = this.querySelector('[slot="center"]');
        if (hasSlot) {
            return html`<slot name="center"></slot>`;
        }
        const title = this._resolveTitle();
        if (!title) return html``;
        return html`<h1 class="title">${title}</h1>`;
    }

    _renderRight(): TemplateResult {
        return html`<slot name="right"></slot>`;
    }

    override render(): TemplateResult {
        return html`
            <div class="bar">
                <div class="slot-left">${this._renderLeft()}</div>
                <div class="slot-center">${this._renderCenter()}</div>
                <div class="slot-right">${this._renderRight()}</div>
            </div>
        `;
    }
}

customElements.define('platform-top-bar', PlatformTopBar);
