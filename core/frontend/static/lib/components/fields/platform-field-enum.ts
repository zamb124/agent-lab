import { fieldFeedback, type FieldFeedback } from '../../platform-element/field-feedback.js';
import { filterOptions, isOptionKey, nextSelectableOption } from '../combobox-navigation.js';
import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../../platform-element/index.js';
import { isPlainRecord } from '../../events/payload.js';
import '../platform-popover.js';
import '../platform-icon.js';
import type { PlatformPopover } from '../platform-popover.js';

function enumText(value: string | null | undefined): string {
    return value === undefined || value === null ? '' : value;
}

/**
 * Перечисление — type `enum` у `platform-field`.
 *
 * `config.values`: строки `['active', ...]` или `{ value, label }[]`.
 * Пустой string как value только через `{ value: '', label: '...' }`.
 *
 * Edit: выпадающий список в стиле field-pill с **инлайн-поиском** (одно поле
 * фильтрует label/value). Нативный `<select>` не используется.
 *
 * Список живёт в `platform-popover`: он уносит слой в `document.body`, поэтому
 * список не обрезается `overflow` предков (floating panel, скролл редактора
 * ноды) и лежит выше панелей с большим z-index. Позиционирование, закрытие по
 * клику мимо и по Escape — тоже на попапе.
 *
 * Если нет явного `value: ''`, список добавляет пустой пункт для сброса.
 * `config.allowBlank: false` выключает этот пункт для обязательного выбора.
 * `values[].badge` adds a read-only { label, tone, hint } beside the option. It is not part of the stored value.
 * `config.disabledGroup` отделяет недоступные варианты от listbox.
 * `config.remote` сообщает запрос через enum-search. Меняет значение только явный выбор.
 * В таком каталоге только явный выбор меняет значение, уход к действию сохраняет черновик.
 * Действия в `config.disabledActions` — локальные шаблоны рядом с вариантом.
 */

interface EnumOption {
    badge?: { label: string; tone: 'neutral' | 'success' | 'accent'; hint: string };
    disabledReason?: string;
    value: string;
    label: string;
}

function normalizeOption(raw: unknown): EnumOption {
    if (typeof raw === 'string') {
        if (raw === '') {
            throw new Error(
                "platform-field-enum: empty string in values[] is invalid; use { value: '', label: '...' }",
            );
        }
        return { value: raw, label: raw };
    }
    if (isPlainRecord(raw)) {
        const optValue = raw.value;
        if (typeof optValue !== 'string') {
            throw new Error('platform-field-enum: option.value must be a string');
        }
        const labelRaw = raw.label;
        if (optValue === '') {
            if (typeof labelRaw !== 'string' || labelRaw.length === 0) {
                throw new Error(
                    'platform-field-enum: option with empty value requires non-empty option.label',
                );
            }
            return { value: '', label: labelRaw };
        }
        const label = typeof labelRaw === 'string' && labelRaw.length > 0 ? labelRaw : optValue;
        if (typeof raw.disabledReason === 'string' && raw.disabledReason.trim()) {
            return { value: optValue, label, disabledReason: raw.disabledReason };
        }
        if (isPlainRecord(raw.badge)) {
            const { label: text, tone, hint } = raw.badge;
            if (typeof text !== 'string' || typeof hint !== 'string'
                || (tone !== 'neutral' && tone !== 'success' && tone !== 'accent')) {
                throw new Error('platform-field-enum: invalid option badge');
            }
            return { value: optValue, label, badge: { label: text, tone, hint } };
        }
        return { value: optValue, label };
    }
    throw new Error(`platform-field-enum: option must be string or {value, label}; got ${typeof raw}`);
}

function normalizedQuery(raw: unknown): string {
    return raw == null ? '' : String(raw).trim().toLowerCase();
}

export class PlatformFieldEnum extends PlatformElement {
    static i18nNamespace = 'platform';

    declare fieldFeedback: FieldFeedback | undefined;

    static override properties: PropertyDeclarations = {
        fieldFeedback: { attribute: false },
        value: { type: String },
        mode: { type: String },
        disabled: { type: Boolean },
        config: { type: Object },
        placeholder: { type: String },
        menuAnchor: { attribute: false },
        _filterQuery: { type: String, state: true },
        _listOpen: { type: Boolean, state: true },
    };

    declare value: string | null;
    declare mode: string;
    declare disabled: boolean;
    declare config: Record<string, unknown>;
    declare placeholder: string;
    declare menuAnchor: HTMLElement | null;
    declare _filterQuery: string;
    declare _listOpen: boolean;

    // Не реактивное поле: anchor нужен popover'у только в момент `?open`,
    // а `_listOpen` и так вызывает ререндер — state-поле давало лишний
    // update-цикл и варнинг "scheduled an update after an update completed".
    _anchor: HTMLElement | null;
    _skipBlurSync: boolean;
    _deferOptionFilter: boolean;
    _listDomId: string;
    private _cursor = -1;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                min-width: 0;
                width: 100%;
                flex: 1;
            }

            .field-pill-enum-input:not(:focus) {
                text-overflow: ellipsis;
            }

            .enum-chip {
                display: inline-flex;
                align-items: center;
                padding: var(--space-1) var(--space-3);
                font-size: var(--text-sm);
                font-weight: var(--field-pill-input-weight);
                background: var(--accent-subtle);
                color: var(--text-primary);
                border-radius: var(--radius-full);
            }

            .enum-list {
                margin: 0;
                padding: var(--space-1) 0;
                list-style: none;
            }

            .enum-option[data-remote] {
                min-height: var(--control-min-tap-target);
                box-sizing: border-box;
            }
            .enum-option[data-remote] .enum-option-label {
                white-space: normal;
                overflow-wrap: anywhere;
            }
            .enum-option[data-remote] .enum-option-copy small {
                color: var(--text-tertiary);
                font-family: var(--font-mono);
            }
            .enum-option {
                margin: 0;
                padding: var(--space-2) var(--space-3);
                cursor: pointer;
                font-size: var(--field-pill-readonly-muted-size);
                font-weight: var(--font-medium);
                line-height: var(--leading-tight);
                color: var(--text-primary);
                display: flex;
                align-items: center;
                gap: var(--space-2);
            }

            .enum-option-label {
                flex: 1;
                min-width: 0;
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }

            .enum-option-badge {
                flex: none; max-width: 46%; overflow-wrap: anywhere;
                font-size: var(--text-xs); font-weight: var(--font-semibold);
                border-radius: var(--radius-full); padding: 3px var(--space-2);
                background: var(--glass-tint-subtle); color: var(--text-secondary);
            }
            .enum-option-badge[data-tone=accent] { background: var(--accent-subtle); color: var(--accent); }
            .enum-option-badge[data-tone=success] { background: var(--success-bg); color: var(--success); }
            .enum-option-check {
                flex: none;
                color: var(--accent);
            }

            .enum-option[aria-disabled="true"] {
                color: var(--text-secondary);
                background: transparent;
                cursor: not-allowed;
            }
            .enum-option-copy { display: grid; gap: var(--space-1); flex: 1; min-width: 0; }
            .enum-option-copy small { font-size: var(--text-xs); line-height: 1.4; overflow-wrap: anywhere; }
            .enum-lock { flex: none; color: var(--text-secondary); }
            .enum-section {
                display: flex;
                align-items: baseline;
                gap: var(--space-2);
                padding: var(--space-2) var(--space-3) var(--space-1);
                border-top: 1px solid var(--border-subtle);
                font-size: var(--text-xs);
                font-weight: var(--font-medium);
                color: var(--text-secondary);
            }
            .enum-section span { margin-inline-start: auto; font-variant-numeric: tabular-nums; }
            .enum-blocked { display: flex; align-items: center; padding-inline-end: var(--space-2); }
            .enum-blocked .enum-option { flex: 1; min-width: 0; padding-inline-end: var(--space-2); }
            .enum-blocked .enum-option-label { white-space: normal; overflow-wrap: anywhere; }
            .enum-blocked .enum-lock { order: -1; }
            .enum-section + .enum-list { padding-top: 0; }
            @media (pointer: coarse), (max-width: 600px) {
                .enum-option { box-sizing: border-box; min-height: 44px; }
            }
            .enum-option:not([aria-disabled="true"]):hover,
            .enum-option:focus {
                outline: none;
                background: var(--accent-subtle);
            }

            .enum-option--selected {
                background: var(--glass-solid-subtle);
                font-weight: var(--font-semibold);
            }

            .enum-option[data-active],
            .enum-option--selected:not([aria-disabled="true"]):hover {
                background: var(--accent-subtle);
            }

            .enum-empty {
                margin: 0;
                padding: var(--space-2) var(--space-3);
                font-size: var(--field-pill-readonly-muted-size);
                color: var(--text-tertiary);
                list-style: none;
            }
        `,
    ];

    constructor() {
        super();
        this.value = '';
        this.mode = 'view';
        this.disabled = false;
        this.config = {};
        this.placeholder = '';
        this._filterQuery = '';
        this._listOpen = false;
        this._skipBlurSync = false;
        this._deferOptionFilter = false;
        this.menuAnchor = null;
        this._listDomId = `pf-enum-${Math.random().toString(36).slice(2, 11)}`;
        this._anchor = null;
    }

    override firstUpdated(changed: PropertyValues<this>): void {
        super.firstUpdated(changed);
        this._ensureAnchor();
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        if (this._listOpen && !this.disabled) {
            // Список меняет высоту при фильтрации, поэтому попап пересчитывается
            // после каждого обновления содержимого.
            this.renderRoot?.querySelector<PlatformPopover>('platform-popover')?.reposition();
        }
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (this.mode !== 'edit') {
            return;
        }
        // Якорь до рендера, в котором popover открывается, — `.anchor` уже
        // связан к моменту `?open` (DOM существует: `_listOpen` поднимается
        // только пользовательским жестом после первого рендера).
        if (this._listOpen) {
            this._ensureAnchor();
        }
        // Пока список открыт — не затирать поисковый ввод при смене reference
        // `.config` у родителя (новый object на каждый render).
        if (this._listOpen) {
            return;
        }
        if (changed.has('value') || changed.has('config')) {
            this._filterQuery = this._displayTextSyncedToValue();
        }
    }

    /**
     * Якорь нужен до showPopover: иначе слой открывается без позиции
     * (static top-left) и outside-dismiss с null-anchor гасит его жестом открытия.
     */
    _ensureAnchor(): HTMLElement | null {
        if (this._anchor instanceof HTMLElement) {
            return this._anchor;
        }
        const wrap = this.renderRoot?.querySelector?.('.field-pill-enum-wrap');
        if (wrap instanceof HTMLElement) {
            this._anchor = wrap;
            return wrap;
        }
        return null;
    }

    get _enumOptions(): EnumOption[] {
        const config = this.config;
        if (!isPlainRecord(config)) {
            return [];
        }
        const values = config.values;
        if (!Array.isArray(values)) {
            return [];
        }
        const items: unknown[] = [];
        for (const item of values) items.push(item);
        return items.map(normalizeOption);
    }

    get _displayOptions(): EnumOption[] {
        const opts = this._enumOptions.slice();
        const hasEmpty = opts.some((o) => o.value === '');
        if (!hasEmpty && this.config?.allowBlank !== false) {
            const blankLabel = this.t('platform_field.enum_blank_fallback')
                ?? 'platform_field.enum_blank_fallback';
            opts.unshift({ value: '', label: blankLabel });
        }
        return opts;
    }

    get _filteredDisplayOptions(): EnumOption[] {
        if (this.config.remote && (this.config.loading || this.config.failed)) return [];
        const opts = this._displayOptions;
        return this._deferOptionFilter ? opts : filterOptions(
            opts, this._filterQuery, option => [option.label, option.value, option.disabledReason, option.badge?.label],
        );
    }

    _labelForValue(value: string | null | undefined): string {
        const normalized = enumText(value);
        for (const opt of this._displayOptions) {
            if (opt.value === normalized) {
                return opt.label;
            }
        }
        return normalized;
    }

    _displayTextSyncedToValue(): string {
        return this._labelForValue(enumText(this.value));
    }

    _renderList(): TemplateResult {
        const ariaList = this.t('platform_field.enum_list_aria') ?? 'platform_field.enum_list_aria';
        const list = this._filteredDisplayOptions;
        const group = this.config.disabledGroup;
        const actions = this.config.disabledActions;
        const locked = typeof group === 'string' ? list.filter(item => item.disabledReason) : [];
        const message = this.config.remote && this.config.loading ? this.t('platform_field.enum_loading')
            : this.config.remote && this.config.failed ? this.t('platform_field.enum_failed')
            : this.t('platform_field.enum_no_matches');
        const listBody = list.length === 0
            ? html`<li class="enum-empty" role="option" aria-disabled="true"><span role="status">${message}</span></li>`
            : list.map((opt, index) => {
                  if (locked.length && opt.disabledReason) return nothing;
                  const selected = enumText(this.value) === opt.value;
                  return html`
                  <li
                      class=${`enum-option${selected ? ' enum-option--selected' : ''}`}
                      id=${`${this._listDomId}-${index}`}
                      ?data-active=${!opt.disabledReason && index === this._cursor}
                      aria-disabled=${opt.disabledReason ? 'true' : nothing}
                      role="option"
                      aria-selected=${selected ? 'true' : 'false'}
                      ?data-remote=${this.config.remote}
                      data-enum-value=${opt.value}
                      @mousedown=${this._onOptionMouseDown}
                      @click=${() => this._pickOption(opt)}
                  >
                      ${opt.disabledReason ? this._lockedLabel(opt) : this.config.remote && this.config.valueLabel && opt.value
                          ? html`<span class="enum-option-copy">
                              <span class="enum-option-label">${opt.label}</span>
                              <small>${this.config.valueLabel} · ${opt.value}</small>
                          </span>`
                          : html`<span class="enum-option-label" title=${opt.label}>${opt.label}</span>`}
                      ${opt.badge ? html`<span class="enum-option-badge" data-tone=${opt.badge.tone}
                          title=${opt.badge.hint}>${opt.badge.label}</span>` : nothing}
                      ${selected && !opt.disabledReason ? html`<platform-icon class="enum-option-check" name="check" size="14"></platform-icon>` : nothing}
                  </li>
              `;
              });

        return html`
            <ul
                id=${this._listDomId}
                class="enum-list"
                role="listbox"
                aria-label=${ariaList}
            >
                ${listBody}
            </ul>
            ${locked.length ? html`
                <div class="enum-section" id=${this._listDomId + '-locked'}>${group}<span>${locked.length}</span></div>
                <ul class="enum-list" aria-labelledby=${this._listDomId + '-locked'}>
                    ${locked.map(opt => html`<li class="enum-blocked">
                        <div class="enum-option" data-enum-value=${opt.value} aria-disabled="true"
                            @mousedown=${this._onOptionMouseDown}>${this._lockedLabel(opt)}</div>
                        ${actions instanceof Map ? actions.get(opt.value) : nothing}
                    </li>`)}
                </ul>` : nothing}
        `;
    }

    private _lockedLabel(opt: EnumOption) {
        return html`<span class="enum-option-copy">
            <span class="enum-option-label" title=${opt.label}>${opt.label}</span>
            <small>${opt.disabledReason}</small>
        </span>
        <platform-icon class="enum-lock" name="lock" size="16" aria-hidden="true"></platform-icon>`;
    }

    _onPopoverDismiss(): void {
        this._listOpen = false;
        this._deferOptionFilter = false;
        this._filterQuery = this._displayTextSyncedToValue();
        this.requestUpdate();
    }

    _onOptionMouseDown(e: MouseEvent): void {
        e.preventDefault();
    }

    _pickOption(opt: EnumOption): void {
        if (this.disabled || opt.disabledReason) return;
        const current = this._displayOptions.find(item => item.value === opt.value);
        if (!current || current.disabledReason) return;
        this._skipBlurSync = true;
        this._listOpen = false;
        this._deferOptionFilter = false;
        // A remote selection can be declined while its owner confirms a scope change.
        this._filterQuery = this.config.remote ? this._displayTextSyncedToValue() : opt.label;
        const nextDetail = typeof opt.value === 'string' ? opt.value : String(opt.value);
        this.dispatchEvent(new CustomEvent('change', {
            detail: { value: nextDetail },
            bubbles: true,
            composed: true,
        }));
        this.requestUpdate();
    }

    _openList(selectText = false): void {
        if (this.disabled) return;
        this._ensureAnchor();
        if (!this._listOpen && this.config.remote) {
            this._skipBlurSync = false;
            this._filterQuery = '';
            this._search('');
        }
        this._cursor = -1;
        this._listOpen = true;
        this._deferOptionFilter = true;
        if (selectText) {
            void this.updateComplete.then(() => {
                if (!this._listOpen) {
                    return;
                }
                // Текущее значение превращается в выделенный запрос: ввод
                // заменяет его одной клавишей, а в списке текущий выбор
                // помечен галочкой — «значение» и «запрос» не сосуществуют
                // как два одинаковых текста на экране.
                const input = this.renderRoot?.querySelector('input.field-pill-enum-input');
                if (input instanceof HTMLInputElement && input.matches(':focus')) {
                    input.select();
                }
                this.renderRoot
                    ?.querySelector('.enum-option--selected')
                    ?.scrollIntoView({ block: 'nearest' });
            });
        }
    }

    _onFocus(event: FocusEvent): void {
        if (this.disabled) return;
        if (this.config.remote) {
            // Restoring focus after a dialog must not clear the committed label or restart a search.
            if (event.target instanceof HTMLInputElement) event.target.select();
            return;
        }
        this._openList(true);
    }

    _onChevronMouseDown(e: MouseEvent): void {
        e.preventDefault();
    }

    _onChevronClick(e: MouseEvent): void {
        e.preventDefault();
        e.stopPropagation();
        if (this.disabled) return;
        this._openList(true);
        const input = this.renderRoot?.querySelector('input.field-pill-enum-input');
        if (input instanceof HTMLInputElement) {
            input.focus();
        }
    }

    _onBlur(): void {
        window.setTimeout(() => {
            if (this._skipBlurSync) {
                this._skipBlurSync = false;
                this._deferOptionFilter = false;
                this.requestUpdate();
                return;
            }
            // New focus can arrive during the deferred option click, including inside the popover.
            if (!this.isConnected || this.matches(':focus-within')) return;
            this._deferOptionFilter = false;
            this._listOpen = false;
            const q = normalizedQuery(this._filterQuery);
            if (q.length > 0 && !this.config.disabledGroup && !this.config.remote) {
                const exact = this._displayOptions.filter(
                    (o) =>
                        normalizedQuery(o.label) === q
                        || normalizedQuery(o.value) === q,
                );
                const chosen = exact[0];
                if (exact.length === 1) {
                    if (chosen === undefined) {
                        throw new Error('platform-field-enum: exact option missing');
                    }
                    if (!chosen.disabledReason && chosen.value !== enumText(this.value)) {
                        this.dispatchEvent(new CustomEvent('change', {
                            detail: { value: chosen.value },
                            bubbles: true,
                            composed: true,
                        }));
                    }
                }
            }
            this._filterQuery = this._displayTextSyncedToValue();
            this.requestUpdate();
        }, 160);
    }

    private _search(query: string) {
        this.dispatchEvent(new CustomEvent('enum-search', {
            detail: { query }, bubbles: true, composed: true,
        }));
    }

    _onFilterInput(e: InputEvent): void {
        const t = e.target;
        if (!(t instanceof HTMLInputElement)) return;
        if (this.disabled) return;
        this._deferOptionFilter = false;
        this._cursor = -1;
        this._skipBlurSync = false;
        this._filterQuery = t.value;
        this._listOpen = true;
        if (this.config.remote) this._search(t.value);
    }

    _onFilterKeydown(e: KeyboardEvent): void {
        if (this.disabled) return;
        if (e.isComposing) return;
        if (e.key === 'Escape' && this._listOpen) {
            e.preventDefault();
            e.stopPropagation();
            this._onPopoverDismiss();
            return;
        }
        if (e.key === 'Enter' && !this._listOpen && this.config.remote) {
            e.preventDefault();
            e.stopPropagation();
            this._openList(true);
            return;
        }
        if (e.key === 'Enter' && this._listOpen) {
            e.preventDefault();
            e.stopPropagation();
            const visible = this._filteredDisplayOptions;
            const option = visible[this._cursor < 0 && visible.length === 1 ? 0 : this._cursor];
            if (option) this._pickOption(option);
            return;
        }
        if (isOptionKey(e, this._listOpen)) {
            e.preventDefault();
            if (!this._listOpen) this._openList();
            this._cursor = nextSelectableOption(e.key, this._cursor, this._filteredDisplayOptions);
            this.requestUpdate();
            void this.updateComplete.then(() => {
                this.renderRoot.querySelector('[data-active]')?.scrollIntoView({ block: 'nearest' });
            });
        }
    }

    override render(): TemplateResult {
        if (this.mode === 'view') {
            if (this.value == null || this.value === '') {
                return html`<span class="field-pill-empty">${(this.t('platform_field.empty_value') || 'platform_field.empty_value')}</span>`;
            }
            const v = typeof this.value === 'string' ? this.value : String(this.value);
            return html`<span class="enum-chip">${this._labelForValue(v)}</span>`;
        }

        const active = this._listOpen && !this.disabled ? this._filteredDisplayOptions[this._cursor] : undefined;
        const ph = typeof this.placeholder === 'string' ? this.placeholder : '';
        const ariaList = this.t('platform_field.enum_list_aria') ?? 'platform_field.enum_list_aria';

        return html`
            <div class="field-pill-enum-wrap">
                <input
                    class="field-pill-input field-pill-enum-input"
                    type="text"
                    spellcheck="false"
                    autocomplete="off"
                    data-canon="search-as-you-type"
                    role="combobox"
                    aria-label=${this.ariaLabel ? this.ariaLabel : ariaList}
                    ${fieldFeedback(this.fieldFeedback)}
                    aria-activedescendant=${active && !active.disabledReason
                        ? `${this._listDomId}-${this._cursor}` : nothing}
                    aria-expanded=${this._listOpen && !this.disabled ? 'true' : 'false'}
                    aria-controls=${this._listDomId}
                    aria-autocomplete="list"
                    id=${`${this._listDomId}-input`}
                    placeholder=${ph}
                    .value=${this._filterQuery}
                    ?disabled=${this.disabled}
                    @input=${this._onFilterInput}
                    @focus=${this._onFocus}
                    @click=${() => { if (this.config.remote && !this._listOpen) this._openList(true); }}
                    @blur=${this._onBlur}
                    @keydown=${this._onFilterKeydown}
                />
                <button
                    class="field-pill-enum-chevron"
                    tabindex=${this._listOpen && this.config.disabledActions instanceof Map && this.config.disabledActions.size ? '-1' : nothing}
                    type="button"
                    aria-label=${ariaList}
                    aria-controls=${this._listDomId}
                    aria-expanded=${this._listOpen && !this.disabled ? 'true' : 'false'}
                    ?disabled=${this.disabled}
                    @mousedown=${this._onChevronMouseDown}
                    @click=${this._onChevronClick}
                ><platform-icon name="chevron-down" size="18"></platform-icon></button>
            </div>
            <platform-popover
                trigger="manual"
                role="presentation"
                .restoreFocus=${false}
                placement="bottom-start"
                match-width
                offset="4"
                .anchor=${this.menuAnchor ?? this._anchor}
                ?open=${this._listOpen && !this.disabled}
                @focusout=${this._onBlur}
                @popover-dismiss=${this._onPopoverDismiss}
            >
                ${this._listOpen && !this.disabled ? this._renderList() : nothing}
            </platform-popover>
        `;
    }
}

customElements.define('platform-field-enum', PlatformFieldEnum);
