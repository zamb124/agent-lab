/**
 * Пикер модели композера Flow UI: strict catalog selection с инлайн-поиском.
 * Автономен для embed: LitElement, ``--flow-ui-*`` токены и строки ``flowUIText``.
 */

import { css, html, LitElement, nothing, type PropertyValues, type TemplateResult } from 'lit';
import type { LLMSelection } from '../../a2a/contract.gen.js';
import { computeFloatingPosition, readViewportSize } from '../../utils/floating-position.js';
import type { FlowUiModelOption } from '../runtime/model-registry.js';
import { flowUIText } from '../utils/text.js';
import { flowUIGlyph } from '../utils/glyph.js';

interface ModelPickerItem {
    key: string;
    label: string;
    meta: string;
    selection: LLMSelection | null;
}

function sameSelection(left: LLMSelection, right: LLMSelection): boolean {
    return left.provider === right.provider && left.model === right.model;
}

function selectionKey(selection: LLMSelection): string {
    return `${selection.provider}/${selection.model}`;
}

let pickerSequence = 0;

export class FlowUiModelPicker extends LitElement {
    static override properties = {
        options: { attribute: false },
        selected: { attribute: false },
        disabled: { type: Boolean },
        locale: { attribute: true },
        platformUiOrigin: { attribute: false },
        _open: { state: true },
        _query: { state: true },
        _activeIndex: { state: true },
        _menu: { state: true },
    };

    declare options: FlowUiModelOption[];
    declare selected: LLMSelection | null;
    declare disabled: boolean;
    declare locale: string;
    declare platformUiOrigin: string;
    declare _open: boolean;
    declare _query: string;
    declare _activeIndex: number;
    declare _menu: { placement: 'up' | 'down'; left: number; width: number; maxHeight: number };
    private _focusSearch = true;

    private readonly _id = `flow-ui-model-picker-${++pickerSequence}`;
    private readonly _onDocumentPointerDown = (event: PointerEvent) => {
        if (!this._open) return;
        if (!event.composedPath().includes(this)) this._closeMenu(false);
    };

    static override styles = css`
        :host { position: relative; display: inline-flex; min-width: 0; max-width: 100%; }
        .trigger {
            min-width: 0; max-width: 230px; height: 30px; padding: 0 8px 0 11px;
            border-radius: var(--flow-ui-radius-full, 9999px);
            border: 1px solid var(--flow-ui-border);
            background: var(--flow-ui-card); color: var(--flow-ui-text);
            font: inherit; font-size: var(--flow-ui-font-size-xs, 12px);
            display: inline-flex; align-items: center; gap: 5px;
            cursor: pointer; transition: var(--flow-ui-transition);
        }
        .trigger:hover:not(:disabled), .trigger[aria-expanded='true'] {
            color: var(--flow-ui-text); border-color: color-mix(in srgb, var(--flow-ui-accent) 34%, var(--flow-ui-border));
        }
        .trigger:focus-visible { outline: none; box-shadow: var(--flow-ui-focus-ring); }
        .trigger:disabled { cursor: default; opacity: .6; }
        .current { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .chevron { display: inline-flex; flex: none; opacity: .72; }
        .chevron .fu-glyph { filter: var(--flow-ui-glyph-filter); }
        .menu {
            position: absolute; bottom: calc(100% + 8px); z-index: 50; box-sizing: border-box;
            display: flex; flex-direction: column; overflow: hidden;
            border-radius: var(--flow-ui-radius-lg, 16px);
            border: 1px solid var(--flow-ui-border);
            background: var(--flow-ui-panel-strong);
            color: var(--flow-ui-text);
            box-shadow: var(--flow-ui-panel-shadow);
            animation: model-menu-in .14s ease-out;
        }
        .menu[data-placement='down'] { top: calc(100% + 8px); bottom: auto; }
        @keyframes model-menu-in {
            from { opacity: 0; transform: translateY(5px) scale(.98); }
            to { opacity: 1; transform: none; }
        }
        .search-row { padding: 8px; border-bottom: 1px solid var(--flow-ui-border); }
        .search {
            width: 100%; box-sizing: border-box; height: 32px; padding: 0 10px;
            border-radius: var(--flow-ui-radius-md, 12px);
            border: 1px solid var(--flow-ui-border);
            background: var(--flow-ui-input); color: var(--flow-ui-text);
            font: inherit; font-size: var(--flow-ui-font-size-sm, 13px); outline: none;
        }
        .search:focus { border-color: var(--flow-ui-focus-border); box-shadow: var(--flow-ui-field-ring); }
        .search::placeholder { color: var(--flow-ui-muted); }
        .list {
            overflow-y: auto; min-height: 0; padding: 5px;
            scrollbar-width: thin;
        }
        .option {
            width: 100%; border: 0; border-radius: var(--flow-ui-radius-md, 12px);
            background: transparent; color: var(--flow-ui-text);
            font: inherit; text-align: left; cursor: pointer;
            display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: 8px;
            padding: 8px 9px;
        }
        .option[data-active='true'] { background: var(--flow-ui-accent-muted); }
        .option[data-selected='true'] .label { color: var(--flow-ui-accent); font-weight: 620; }
        .text { min-width: 0; display: grid; gap: 1px; }
        .label { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--flow-ui-font-size-sm, 13px); }
        .meta { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--flow-ui-muted); font-size: var(--flow-ui-font-size-xs, 12px); line-height: 1.25; }
        .check { display: inline-flex; color: var(--flow-ui-accent); }
        .check .fu-glyph { filter: none; }
        .empty { padding: 18px 12px 20px; color: var(--flow-ui-muted); font-size: var(--flow-ui-font-size-sm, 13px); text-align: center; }
        @media (pointer: coarse) {
            .trigger { height: 40px; font-size: 13px; }
            .search { height: 40px; font-size: 16px; }
            .option { min-height: 44px; }
        }
        @media (prefers-reduced-motion: reduce) {
            .trigger, .menu { transition: none; animation: none; }
        }
    `;

    constructor() {
        super();
        this.options = [];
        this.selected = null;
        this.disabled = false;
        this.locale = 'ru';
        this.platformUiOrigin = '';
        this._open = false;
        this._query = '';
        this._activeIndex = 0;
    }

    override connectedCallback() {
        super.connectedCallback();
        document.addEventListener('pointerdown', this._onDocumentPointerDown, true);
    }

    override disconnectedCallback() {
        this._closeMenu(false);
        document.removeEventListener('pointerdown', this._onDocumentPointerDown, true);
        super.disconnectedCallback();
    }

    override updated(changed: PropertyValues<this>) {
        if (changed.has('_open') && this._open && this._focusSearch) {
            const input = this.renderRoot.querySelector<HTMLInputElement>('.search');
            input?.focus();
            input?.select();
        }
        if (this._open) this._scrollActiveIntoView();
    }

    private _items(): ModelPickerItem[] {
        return [
            {
                key: 'default',
                label: flowUIText(this.locale, 'model_default'),
                meta: flowUIText(this.locale, 'model_default_hint'),
                selection: null,
            },
            ...this.options.map((option) => ({
                key: selectionKey(option.selection),
                label: option.label,
                meta: `${option.selection.provider} · ${option.selection.model}`,
                selection: option.selection,
            })),
        ];
    }

    private _visibleItems(): ModelPickerItem[] {
        const query = this._query.trim().toLocaleLowerCase();
        const items = this._items();
        if (query === '') return items;
        return items.filter((item) => `${item.label} ${item.meta}`.toLocaleLowerCase().includes(query));
    }

    private _selectedIndex(items: ModelPickerItem[]): number {
        if (this.selected === null) return 0;
        const index = items.findIndex((item) => item.selection !== null && sameSelection(item.selection, this.selected!));
        return index === -1 ? 0 : index;
    }

    private readonly _positionMenu = () => {
        const viewport = readViewportSize();
        const rect = this.getBoundingClientRect();
        const left = rect.left - (window.visualViewport?.offsetLeft ?? 0);
        const top = rect.top - (window.visualViewport?.offsetTop ?? 0);
        const width = Math.max(0, Math.min(330, viewport.width - 32));
        const position = computeFloatingPosition({
            anchorRect: { left, top, width: rect.width, height: rect.height },
            floatingRect: { width, height: 390 }, placement: 'top-start', offset: 8, viewport, viewportPadding: 16,
        });
        this._menu = {
            placement: position.placement.startsWith('top') ? 'up' : 'down',
            left: position.x - left, width, maxHeight: Math.min(390, position.maxHeight),
        };
    };

    private _openMenu(focusSearch = true) {
        if (this.disabled) return;
        this._focusSearch = focusSearch;
        this._positionMenu();
        window.addEventListener('resize', this._positionMenu);
        window.visualViewport?.addEventListener('resize', this._positionMenu);
        window.visualViewport?.addEventListener('scroll', this._positionMenu);
        this._query = '';
        this._open = true;
        this._activeIndex = this._selectedIndex(this._visibleItems());
    }

    private _closeMenu(restoreFocus: boolean) {
        if (!this._open) return;
        window.removeEventListener('resize', this._positionMenu);
        window.visualViewport?.removeEventListener('resize', this._positionMenu);
        window.visualViewport?.removeEventListener('scroll', this._positionMenu);
        this._open = false;
        this._query = '';
        if (restoreFocus) this.renderRoot.querySelector<HTMLButtonElement>('.trigger')?.focus();
    }

    private _toggleMenu(event: MouseEvent) {
        if (this._open) this._closeMenu(true);
        else this._openMenu(event.detail === 0 || !matchMedia('(pointer: coarse)').matches);
    }

    private _choose(item: ModelPickerItem) {
        this.dispatchEvent(new CustomEvent('model-select', {
            detail: { selection: item.selection },
            bubbles: true,
            composed: true,
        }));
        this._closeMenu(true);
    }

    private _moveActive(delta: number) {
        const items = this._visibleItems();
        if (items.length === 0) return;
        this._activeIndex = (this._activeIndex + delta + items.length) % items.length;
    }

    private _scrollActiveIntoView() {
        this.renderRoot.querySelector('.option[data-active="true"]')?.scrollIntoView({ block: 'nearest' });
    }

    private _onTriggerKeydown(event: KeyboardEvent) {
        if (this.disabled) return;
        if (this._open && event.key === 'Escape') {
            event.stopPropagation();
            this._closeMenu(true);
            return;
        }
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault();
            this._openMenu();
        }
    }

    private _onSearchInput(event: Event) {
        const target = event.target;
        if (!(target instanceof HTMLInputElement)) throw new Error('flow-ui model picker: search target must be input');
        this._query = target.value;
        this._activeIndex = 0;
    }

    private _onSearchKeydown(event: KeyboardEvent) {
        const items = this._visibleItems();
        if (event.key === 'Escape') {
            event.preventDefault();
            event.stopPropagation();
            this._closeMenu(true);
            return;
        }
        if (event.key === 'ArrowDown') {
            event.preventDefault();
            this._moveActive(1);
            return;
        }
        if (event.key === 'ArrowUp') {
            event.preventDefault();
            this._moveActive(-1);
            return;
        }
        if (event.key === 'Home') {
            event.preventDefault();
            this._activeIndex = 0;
            return;
        }
        if (event.key === 'End') {
            event.preventDefault();
            this._activeIndex = Math.max(0, items.length - 1);
            return;
        }
        if (event.key === 'Enter') {
            event.preventDefault();
            const activeIndex = Math.min(this._activeIndex, Math.max(0, items.length - 1));
            const item = items[activeIndex];
            if (item !== undefined) this._choose(item);
        }
    }

    private _renderOption(item: ModelPickerItem, index: number, active: boolean): TemplateResult {
        const selected = item.selection === null
            ? this.selected === null
            : this.selected !== null && sameSelection(item.selection, this.selected);
        return html`<button type="button" class="option" id=${`${this._id}-option-${index}`}
            role="option" aria-selected=${selected ? 'true' : 'false'}
            data-active=${active ? 'true' : 'false'} data-selected=${selected ? 'true' : 'false'}
            @mouseenter=${() => { this._activeIndex = index; }}
            @click=${() => this._choose(item)}>
            <span class="text">
                <span class="label">${item.label}</span>
                ${item.meta && item.meta !== item.label ? html`<span class="meta">${item.meta}</span>` : nothing}
            </span>
            ${selected ? html`<span class="check">${flowUIGlyph('check', 14, this.platformUiOrigin)}</span>` : nothing}
        </button>`;
    }

    override render(): TemplateResult {
        const current = this.selected === null
            ? flowUIText(this.locale, 'model_default')
            : (this.options.find((option) => sameSelection(option.selection, this.selected!))?.label ?? this.selected.model);
        const items = this._open ? this._visibleItems() : [];
        const activeIndex = Math.min(this._activeIndex, Math.max(0, items.length - 1));
        const activeDescendant = items.length > 0 ? `${this._id}-option-${activeIndex}` : '';
        const label = flowUIText(this.locale, 'model_picker');
        return html`
            <button type="button" class="trigger" aria-label=${`${label}, ${current}`} title=${current}
                aria-haspopup="listbox" aria-expanded=${this._open ? 'true' : 'false'} aria-controls=${`${this._id}-list`}
                ?disabled=${this.disabled} @click=${this._toggleMenu} @keydown=${this._onTriggerKeydown}>
                <span class="current">${current}</span>
                <span class="chevron">${flowUIGlyph(this._open ? 'chevron-up' : 'chevron-down', 12, this.platformUiOrigin)}</span>
            </button>
            ${this._open ? html`<div class="menu" data-placement=${this._menu.placement}
                style="left:${this._menu.left}px;width:${this._menu.width}px;max-height:${this._menu.maxHeight}px">
                <div class="search-row">
                    <input class="search" data-canon="search-as-you-type" type="text" role="combobox"
                        spellcheck="false" autocomplete="off"
                        aria-expanded="true" aria-controls=${`${this._id}-list`} aria-autocomplete="list"
                        aria-activedescendant=${activeDescendant}
                        placeholder=${flowUIText(this.locale, 'model_search_placeholder')}
                        .value=${this._query}
                        @input=${this._onSearchInput} @keydown=${this._onSearchKeydown}>
                </div>
                <div class="list" id=${`${this._id}-list`} role="listbox" aria-label=${label}>
                    ${items.length > 0
                        ? items.map((item, index) => this._renderOption(item, index, index === activeIndex))
                        : html`<div class="empty">${flowUIText(this.locale, 'model_picker_empty')}</div>`}
                </div>
            </div>` : nothing}
        `;
    }
}

if (!customElements.get('flow-ui-model-picker')) customElements.define('flow-ui-model-picker', FlowUiModelPicker);

declare global {
    interface HTMLElementTagNameMap {
        'flow-ui-model-picker': FlowUiModelPicker;
    }
}
