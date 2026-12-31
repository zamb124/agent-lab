/**
 * Пикер модели композера Flow UI: strict catalog selection с инлайн-поиском.
 * Автономен для embed: LitElement, ``--flow-ui-*`` токены и строки ``flowUIText``.
 */

import { css, html, LitElement, nothing, type PropertyValues, type TemplateResult } from 'lit';
import type { ChatPreference } from '../../components/llm/llm-selection.js';
import { ModelPricePreview, modelPriceStyles, type ModelPriceReader } from '../../components/llm/model-price-preview.js';
import { positionTopLayerMenu } from '../../utils/floating-position.js';
import { watchProviderSettings } from '../../components/llm/provider-settings-link.js';
import { LINNEX_LLM_PROVIDER } from '../../components/llm/model-choice.js';
import { filterOptions, nextSelectableOption } from '../../components/combobox-navigation.js';
import {
    chatPickerItems, chatPickerView, modelPayment, selectedPickerIndex, sameSelection, visiblePickerItems, type ChatModelOption, type ModelPickerItem,
} from '../../components/llm/model-registry.js';
import { flowUIText } from '../utils/text.js';
import { dismissOnOutsidePress } from './platform-flow-ui-helpers.js';
import { flowUIGlyph } from '../utils/glyph.js';

let pickerSequence = 0;

export class FlowUiModelPicker extends LitElement {
    static override properties = {
        client: { attribute: false },
        companyId: { attribute: false },
        userId: { attribute: false },
        options: { attribute: false },
        selected: { attribute: false },
        disabled: { type: Boolean },
        locale: { attribute: true },
        platformUiOrigin: { attribute: false },
        _open: { state: true },
        _query: { state: true },
        _availableOnly: { state: true },
        _activeIndex: { state: true },
    };

    declare client: ModelPriceReader | null;
    declare companyId: string;
    declare userId: string;
    private readonly _prices = new ModelPricePreview(this);
    declare options: ChatModelOption[];
    declare selected: ChatPreference;
    declare disabled: boolean;
    declare locale: string;
    declare platformUiOrigin: string;
    declare _open: boolean;
    declare _query: string;
    declare _availableOnly: boolean;
    declare _activeIndex: number;
    private _focusSearch = true;

    private readonly _id = `flow-ui-model-picker-${++pickerSequence}`;
    static override styles = [modelPriceStyles, css`
        :host { position: relative; display: inline-flex; min-width: 0; max-width: 100%; }
        .trigger {
            min-width: 0; max-width: min(100%, 230px); height: 36px; padding: 0 8px 0 11px;
            border-radius: var(--flow-ui-radius-full); border: 0;
            background: transparent; color: var(--flow-ui-text-secondary);
            font: inherit; font-size: var(--flow-ui-font-size-sm);
            display: inline-flex; align-items: center; gap: 5px;
            cursor: pointer; transition: var(--flow-ui-transition);
        }
        .trigger:hover:not(:disabled), .trigger[aria-expanded='true'] {
            color: var(--flow-ui-text); background: var(--flow-ui-surface-hover);
        }
        .trigger:focus-visible { outline: none; box-shadow: var(--flow-ui-focus-ring); }
        .trigger:disabled { cursor: default; opacity: .6; }
        .current { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        @container (max-width: 440px) {
            .trigger[data-compact] .current { display: none; }
            .trigger[data-compact]::before { content: attr(data-compact); line-height: 1.2; text-wrap: balance; }
        }
        .chevron { display: inline-flex; flex: none; opacity: .72; }
        .chevron .fu-glyph { filter: var(--flow-ui-glyph-filter); }
        .menu {
            position: absolute; bottom: calc(100% + 8px); z-index: 50; box-sizing: border-box;
            margin: 0; padding: 0;
            display: flex; flex-direction: column; overflow: hidden;
            border-radius: var(--flow-ui-radius-lg, var(--radius-lg));
            border: 1px solid var(--flow-ui-border);
            background: var(--flow-ui-panel-strong);
            color: var(--flow-ui-text);
            box-shadow: var(--flow-ui-panel-shadow);
            animation: model-menu-in .14s ease-out;
        }
        .menu:popover-open { position: fixed; }
        @keyframes model-menu-in {
            from { opacity: 0; transform: translateY(5px) scale(.98); }
            to { opacity: 1; transform: none; }
        }
        .lens { position: absolute; inset-inline-start: 20px; top: 50%; transform: translateY(-50%); display: flex;
            pointer-events: none; filter: var(--flow-ui-glyph-filter); }
        .menu { --control-size: 40px; }
        .search-row { flex: none; position: relative; padding: 8px; border-bottom: 1px solid var(--flow-ui-border); }
        .search {
            width: 100%; box-sizing: border-box; height: var(--control-size); padding: 0 var(--control-size) 0 36px;
            border-radius: var(--flow-ui-radius-full, var(--radius-full));
            border: 1px solid var(--flow-ui-border);
            background: var(--flow-ui-input); color: var(--flow-ui-text);
            font: inherit; font-size: var(--flow-ui-font-size-sm, 13px); outline: none;
        }
        .clear-query {
            position: absolute; inset-inline-end: 8px; top: 8px; display: grid; place-items: center;
            width: var(--control-size); height: var(--control-size); padding: 0; border: 0;
            border-radius: var(--flow-ui-radius-full, var(--radius-full)); background: transparent; cursor: pointer;
        }
        .clear-query .fu-glyph { filter: var(--flow-ui-glyph-filter); }
        .clear-query:hover { background: var(--flow-ui-accent-muted); }
        .clear-query:focus-visible, .reveal:focus-visible { outline: 2px solid var(--flow-ui-focus-border); }
        .reveal {
            display: block; margin: 8px auto 0; padding: 0 14px; min-height: var(--control-size);
            border: 0; border-radius: var(--flow-ui-radius-md, var(--radius-md)); cursor: pointer;
            background: var(--flow-ui-accent-muted); color: var(--flow-ui-accent); font: inherit; font-weight: 600;
        }
        .search:focus { border-color: var(--flow-ui-focus-border); box-shadow: var(--flow-ui-field-ring); }
        .search::placeholder { color: var(--flow-ui-muted); }
        .locked-row { display: flex; align-items: center; gap: 4px; }
        .locked-row .option { flex: 1; min-width: 0; }
        .menu > provider-settings-link { flex: none; padding: 5px 10px; border-top: 1px solid var(--flow-ui-border); }
        .selection-issue {
            margin-bottom: 5px; padding: 9px 9px 4px;
            display: grid; grid-template-columns: auto minmax(0, 1fr); column-gap: 8px; align-items: center;
            border: 1px solid var(--flow-ui-border);
            border-radius: var(--flow-ui-radius-md, var(--radius-md)); background: var(--flow-ui-input);
        }
        .selection-issue .reason { color: var(--flow-ui-text-secondary); }
        .selection-issue provider-settings-link { grid-column: 2; margin-inline-start: -4px; }
        .list {
            flex: 1 1 auto; overflow-y: auto; min-height: 0; padding: 5px;
            scrollbar-width: thin; overscroll-behavior: contain;
        }
        .option {
            width: 100%; border: 0; border-radius: var(--flow-ui-radius-md, var(--radius-md));
            background: transparent; color: var(--flow-ui-text);
            font: inherit; text-align: left; cursor: pointer;
            display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: 8px;
            padding: 8px 9px;
        }
        .filters {
            display: flex; gap: 4px; padding: 5px 9px 0; flex: none;
        }
        .filters button {
            min-height: 34px; padding: 4px 10px; border: none; border-radius: var(--flow-ui-radius-full, var(--radius-full));
            font: inherit; font-size: var(--flow-ui-font-size-xs, 12px); font-weight: 560;
            color: var(--flow-ui-text-secondary); background: transparent; cursor: pointer;
        }
        .filters button[aria-pressed=true] { color: var(--flow-ui-accent); background: var(--flow-ui-accent-muted); }
        .filters button:focus-visible { outline: 2px solid var(--flow-ui-focus-border); }
        .filters span { font-variant-numeric: tabular-nums; margin-inline-start: 5px; }
        .section {
            display: flex; align-items: center; gap: 8px;
            letter-spacing: .01em;
            border-top: 1px solid var(--flow-ui-border); margin-top: 5px; padding: 10px 9px 4px;
            font-size: var(--flow-ui-font-size-xs, 12px); font-weight: 600; color: var(--flow-ui-muted);
        }
        .section:first-child { margin-top: 0; border: 0; padding-top: 5px; }
        .section span { margin-inline-start: auto; font-variant-numeric: tabular-nums; }
        .option:disabled, .option:disabled[data-selected='true'] .label {
            cursor: not-allowed; color: var(--flow-ui-text-secondary); opacity: 1;
        }
        .symbol {
            display: grid; place-items: center; width: 30px; height: 30px;
            border-radius: var(--flow-ui-radius-md, var(--radius-md));
            background: var(--flow-ui-accent-muted); color: var(--flow-ui-text);
        }
        .symbol .fu-glyph { filter: var(--flow-ui-glyph-filter); }
        .symbol[data-initial]::before { content: attr(data-initial); font-size: var(--flow-ui-font-size-sm, 13px); font-weight: 620; }
        .option:disabled .symbol { background: var(--flow-ui-input); color: inherit; }
        .lock { display: inline-flex; align-items: center; justify-content: center; }
        .lock .fu-glyph { filter: var(--flow-ui-glyph-filter); }
        .reason { font-size: var(--flow-ui-font-size-xs, 12px); line-height: 1.35; overflow-wrap: anywhere; }
        .option:disabled .meta { color: inherit; }
        .option[data-active='true'] { background: var(--flow-ui-accent-muted); }
        .option[data-selected='true'] .label { color: var(--flow-ui-accent); font-weight: 620; }
        .text { min-width: 0; display: grid; gap: 1px; }
        .label { font-weight: 540; overflow-wrap: anywhere; font-size: var(--flow-ui-font-size-sm, 13px); }
        .meta.hint { white-space: normal; overflow-wrap: anywhere; }
        .meta { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--flow-ui-muted); font-size: var(--flow-ui-font-size-xs, 12px); line-height: 1.25; }
        .check { display: inline-flex; color: var(--flow-ui-accent); }
        .check .fu-glyph { filter: none; }
        .empty { padding: 18px 12px 20px; color: var(--flow-ui-muted); font-size: var(--flow-ui-font-size-sm, 13px); text-align: center; }
        @media (pointer: coarse) {
            :host { --touch-size: var(--flow-ui-tap, var(--control-min-tap-target, 48px)); }
            .trigger { height: var(--touch-size); min-width: var(--touch-size); font-size: 13px; }
            .menu { --control-size: var(--touch-size); }
            .search { font-size: 16px; }
            .option, .filters button { min-height: var(--touch-size); }
        }
        @media (prefers-reduced-motion: reduce) {
            .trigger, .menu { transition: none; animation: none; }
        }
    `];

    constructor() {
        super();
        this.client = null;
        this.companyId = '';
        this.userId = '';
        this.options = [];
        this.selected = null;
        this.disabled = false;
        this.locale = 'ru';
        this.platformUiOrigin = '';
        this._open = false;
        this._availableOnly = false;
        this._query = '';
        this._activeIndex = 0;
        dismissOnOutsidePress(this, () => this._open, () => this._closeMenu(false));
    }

    override updated(changed: PropertyValues<this>) {
        if (!this._open) return;
        if (changed.has('_open')) {
            this._positionMenu();
            const input = this._focusSearch && this.renderRoot.querySelector<HTMLInputElement>('.search');
            if (input) { input.focus({ preventScroll: true }); input.select(); }
            this._scrollActiveIntoView();
        } else if (changed.has('options') || changed.has('selected') || changed.has('_query') || changed.has('_availableOnly')) {
            this.renderRoot.querySelector('.list')?.scrollTo(0, 0);
        }
    }

    private _matches(): ModelPickerItem[] {
        const items = chatPickerItems(this.options, this.locale);
        return filterOptions(items, this._query, item => [item.label, item.meta, item.provider, item.providerId, item.selection?.model, item.disabledReason]);
    }

    private _visibleItems(): ModelPickerItem[] {
        return visiblePickerItems(this._matches(), this._availableOnly);
    }

    private _toggleAvailability(availableOnly: boolean) {
        this._availableOnly = availableOnly;
        this._activeIndex = -1;
        this.renderRoot.querySelector<HTMLInputElement>('.search')?.focus();
    }

    protected override willUpdate(changed: PropertyValues<this>) {
        if (this._open && (changed.has('_open') || changed.has('companyId') || changed.has('userId') || changed.has('client'))) {
            this._prices.load(this.client, this.companyId, this.userId);
        }
        // A refresh may replace the row under the keyboard cursor with a different model.
        if (this._open && !changed.has('_open') && (changed.has('options') || changed.has('selected'))) {
            this._activeIndex = -1;
        }
    }

    private readonly _positionMenu = () => {
        const menu = this.renderRoot.querySelector<HTMLElement>('.menu');
        if (!menu) return;
        positionTopLayerMenu(this, menu, 456, 620);
    };

    private readonly _refreshCatalog = () => { this.dispatchEvent(new CustomEvent('model-catalog-refresh')); };
    private readonly _watchSettings = watchProviderSettings(this, this._refreshCatalog);

    private _openMenu(focusSearch = true) {
        if (this.disabled) return;
        this._refreshCatalog();
        this._focusSearch = focusSearch;
        window.addEventListener('resize', this._positionMenu);
        window.visualViewport?.addEventListener('resize', this._positionMenu);
        window.visualViewport?.addEventListener('scroll', this._positionMenu);
        this._query = '';
        this._availableOnly = false;
        this._open = true;
        this._activeIndex = selectedPickerIndex(this.selected, this._visibleItems());
    }

    private _closeMenu(restoreFocus: boolean) {
        if (!this._open) return;
        this._prices.clear();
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
        if (this.disabled || item.disabledReason) return;
        this.dispatchEvent(new CustomEvent('model-select', {
            detail: { selection: item.selection },
            bubbles: true,
            composed: true,
        }));
        this._closeMenu(true);
    }

    private _scrollActiveIntoView() {
        this.renderRoot.querySelector('.option[data-active="true"]')?.scrollIntoView({ block: 'nearest' });
    }

    private _onEscape(event: KeyboardEvent) {
        if (!this._open || event.isComposing || event.key !== 'Escape') return;
        event.preventDefault();
        event.stopPropagation();
        this._closeMenu(true);
    }

    private _onTriggerKeydown(event: KeyboardEvent) {
        if (this.disabled) return;
        this._onEscape(event);
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault();
            this._openMenu();
        }
    }

    private _clearQuery() {
        this._query = '';
        this._activeIndex = -1;
        this.renderRoot.querySelector<HTMLInputElement>('.search')?.focus();
    }

    private _onSearchInput(event: Event) {
        const target = event.target;
        if (!(target instanceof HTMLInputElement)) throw new Error('flow-ui model picker: search target must be input');
        this._query = target.value;
        this._activeIndex = nextSelectableOption('Home', -1, this._visibleItems());
    }

    private _onSearchKeydown(event: KeyboardEvent) {
        if (event.isComposing) return;
        const items = this._visibleItems();
        if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
            event.preventDefault();
            this._activeIndex = nextSelectableOption(event.key, this._activeIndex, items);
            void this.updateComplete.then(() => this._scrollActiveIntoView());
            return;
        }
        if (event.key === 'Enter') {
            event.preventDefault();
            const item = items[this._activeIndex];
            if (item !== undefined) this._choose(item);
        }
    }

    private _renderOption(item: ModelPickerItem, index: number, active: boolean): TemplateResult {
        const payment = item.disabledReason ? null : modelPayment(item.selection, this.locale);
        const selected = !item.disabledReason && (item.selection === null
            ? this.selected === null
            : this.selected !== null && sameSelection(item.selection, this.selected));
        return html`<button type="button" class="option" id=${`${this._id}-option-${index}`}
            role=${item.disabledReason ? nothing : 'option'} tabindex="-1"
            aria-selected=${item.disabledReason ? nothing : selected ? 'true' : 'false'}
            ?disabled=${!!item.disabledReason} aria-disabled=${item.disabledReason ? 'true' : nothing}
            data-provider=${item.selection?.provider ?? nothing} data-model=${item.selection?.model ?? nothing}
            data-active=${active ? 'true' : 'false'} data-selected=${selected ? 'true' : 'false'}
            @mouseenter=${() => { if (!item.disabledReason) this._activeIndex = index; }}
            @click=${() => this._choose(item)}>
            <span class="symbol" aria-hidden="true"
                data-initial=${!item.disabledReason && item.selection ? item.provider?.slice(0, 1).toLocaleUpperCase() : nothing}>
                ${item.disabledReason || !item.selection
                    ? flowUIGlyph(item.disabledReason ? 'lock' : 'sparkle', 16, this.platformUiOrigin) : nothing}
            </span>
            <span class="text">
                <span class="payment-row" data-route=${payment?.route ?? nothing}>
                    <span class="label" title=${item.selection?.model ?? item.label}>${item.label}</span>
                    ${payment && item.selection && !item.hint ? html`<span class="payment"
                        data-payment=${payment.route}>${payment.label}</span>` : nothing}
                </span>
                ${item.hint ? html`<span class="meta hint">${item.meta}</span>`
                    : item.selection && item.meta !== item.label
                        ? html`<span class="meta">${item.meta}</span>`
                        : nothing}
                ${item.disabledReason ? html`<span class="reason">${item.disabledReason}</span>` : nothing}
            </span>
            ${selected ? html`<span class="check">${flowUIGlyph('check', 14, this.platformUiOrigin)}</span>` : nothing}
        </button>`;
    }

    override render(): TemplateResult {
        const { current, currentPayment, paymentText, description, reason, showIssue, settingsProvider, total, lockedCount, enabledCount, locked, items } =
            chatPickerView(this.options, this.selected, this.locale, this._open ? this._matches() : [],
                !!this._query.trim(), this._availableOnly);
        const activeIndex = this._activeIndex;
        const route = currentPayment?.route;
        const preview = items[activeIndex] ?? (!this._query && !reason ? items[selectedPickerIndex(this.selected, items)] : undefined);
        const settingsLink = html`<provider-settings-link capability="llm_chat" .provider=${settingsProvider ?? ''} @provider-settings-open=${this._watchSettings}
            .locale=${this.locale} .platformUiOrigin=${this.platformUiOrigin}></provider-settings-link>`;
        const activeDescendant = items[activeIndex] && !items[activeIndex]?.disabledReason
            ? `${this._id}-option-${activeIndex}` : nothing;
        const label = flowUIText(this.locale, 'model_picker');
        return html`
            <button type="button" class="trigger" aria-label=${[label, description, paymentText, reason].filter(Boolean).join(', ')} data-route=${route ?? nothing}
                title=${[description, reason || currentPayment?.hint].filter(Boolean).join(' · ')}
                data-compact=${this.selected === null ? flowUIText(this.locale, 'model_default_short') : !paymentText && route === 'free' ? currentPayment?.label : nothing}
                aria-haspopup="listbox" aria-expanded=${this._open ? 'true' : 'false'} aria-controls=${`${this._id}-list`}
                ?disabled=${this.disabled} @click=${this._toggleMenu} @keydown=${this._onTriggerKeydown}>
                ${reason ? html`<span class="lock">${flowUIGlyph('lock', 14, this.platformUiOrigin)}</span>` : nothing}
                <span class="current">${current}</span>
                ${paymentText ? html`<span class="payment" data-payment=${route}>${paymentText}</span>` : nothing}
                <span class="chevron">${flowUIGlyph(this._open ? 'chevron-up' : 'chevron-down', 12, this.platformUiOrigin)}</span>
            </button>
            ${this._open ? html`<div class="menu" popover="manual" @keydown=${this._onEscape}>
                <div class="search-row">
                    <span class="lens">${flowUIGlyph('search', 16, this.platformUiOrigin)}</span>
                    <input class="search" data-canon="search-as-you-type" type="text" role="combobox"
                        spellcheck="false" autocomplete="off"
                        aria-label=${flowUIText(this.locale, 'model_search_placeholder')}
                        aria-expanded="true" aria-controls=${`${this._id}-list`} aria-autocomplete="list"
                        aria-activedescendant=${activeDescendant}
                        placeholder=${flowUIText(this.locale, 'model_search_placeholder')}
                        .value=${this._query}
                        @input=${this._onSearchInput} @keydown=${this._onSearchKeydown}>
                    ${this._query ? html`<button type="button" class="clear-query" @click=${this._clearQuery}
                        aria-label=${flowUIText(this.locale, 'model_clear_query')}>
                        ${flowUIGlyph('close', 16, this.platformUiOrigin)}
                    </button>` : nothing}
                </div>
                ${lockedCount || this._availableOnly ? html`
                    <div class="filters">
                        ${[false, true].map(available => html`<button type="button"
                            aria-pressed=${String(available === this._availableOnly)}
                            aria-controls=${`${this._id}-list`}
                            @click=${() => this._toggleAvailability(available)}>
                            ${flowUIText(this.locale, available ? 'model_available_group' : 'model_all_group')}
                            <span>${available ? total - lockedCount : total}</span>
                        </button>`)}
                    </div>` : nothing}
                <div class="list">
                    ${showIssue ? html`<div class="selection-issue">
                        <span class="symbol" aria-hidden="true">${flowUIGlyph('lock', 16, this.platformUiOrigin)}</span>
                        <span class="text" role="status">
                            <span class="label" title=${description}>${description}</span>
                            <span class="reason">${reason}</span>
                        </span>
                        ${settingsLink}
                    </div>` : nothing}
                    <div id=${`${this._id}-list`} role="listbox" aria-label=${label}>
                        ${items.slice(0, enabledCount).map((item, index) => this._renderOption(item, index, index === activeIndex))}
                    </div>
                    ${!items.length ? html`<div class="empty">
                        <div role="status">${flowUIText(this.locale, lockedCount ? 'model_filtered_out' : 'model_picker_empty')}</div>
                        ${lockedCount ? html`<button type="button" class="reveal" @click=${() => this._toggleAvailability(false)}>
                            ${flowUIText(this.locale, 'model_show_locked')}
                        </button>` : nothing}
                    </div>` : nothing}
                    ${locked.length ? html`
                        <div class="section" id=${`${this._id}-locked`}>
                            ${flowUIText(this.locale, 'model_locked_group')}<span>${locked.length}</span>
                        </div>
                        <div role="group" aria-labelledby=${`${this._id}-locked`}>
                            ${locked.map((item, index) => html`
                                <div class="locked-row">
                                    ${this._renderOption(item, enabledCount + index, false)}
                                    ${item.providerId && item.providerId !== LINNEX_LLM_PROVIDER && item.providerId !== settingsProvider
                                        ? html`<provider-settings-link capability="llm_chat" .provider=${item.providerId} @provider-settings-open=${this._watchSettings}
                                            .connectionLabel=${item.provider || item.label} .locale=${this.locale}
                                            .platformUiOrigin=${this.platformUiOrigin}></provider-settings-link>`
                                        : nothing}
                                </div>`)}
                        </div>` : nothing}
                </div>
                ${this._prices.render(preview, this.selected, this.locale, items)}
                ${showIssue ? nothing : settingsLink}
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
