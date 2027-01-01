import type { PlatformPopover } from '../platform-popover.js';

/**
 * Одна группа действий в порядке приоритета. Смена слота сохраняет саму кнопку,
 * обработчики, disabled и связь с владельцем шаблона.
 */
export class PageHeaderActions {
    private widths = new WeakMap<HTMLElement, number>();
    private share = 0;
    private readonly changes = new MutationObserver(records => {
        for (const { target } of records) {
            if (target === this.host) continue;
            let item: Node | null = target;
            while (item && item.parentNode !== this.host) item = item.parentNode;
            if (item instanceof HTMLElement) this.widths.delete(item);
        }
        this.fit();
    });
    // Moving a command changes the number of title lines and therefore the observed row height.
    private frame: number | null = null;
    private readonly size = new ResizeObserver(() => {
        if (this.frame !== null) return;
        this.frame = requestAnimationFrame(() => {
            this.frame = null;
            this.fit();
        });
    });
    private row?: HTMLElement;
    private group?: HTMLElement;
    private more?: HTMLButtonElement;

    constructor(private readonly host: HTMLElement) {}

    connect(row: HTMLElement, group: HTMLElement, more: HTMLButtonElement): void {
        this.row = row;
        this.group = group;
        this.more = more;
        this.size.observe(row);
        this.host.addEventListener('slotchange', this.onSlotChange);
        this.changes.observe(this.host, {
            subtree: true, childList: true, characterData: true,
            attributes: true, attributeFilter: ['hidden', 'class', 'style', 'aria-label', 'density', 'icon', 'icon-only'],
        });
        this.fit();
    }

    private readonly onSlotChange = (event: Event): void => {
        if (event.target instanceof HTMLSlotElement) this.widths.delete(event.target);
        this.fit();
    };

    disconnect(): void {
        this.host.removeEventListener('slotchange', this.onSlotChange);
        this.widths = new WeakMap();
        this.size.disconnect();
        if (this.frame !== null) cancelAnimationFrame(this.frame);
        this.frame = null;
        this.changes.disconnect();
    }

    /** Сначала измеряем весь ряд. Бюджет на троеточие нужен только при переполнении. */
    fit(): void {
        const { row, group, more } = this;
        if (!row || !group || !more || !this.host.isConnected) return;
        const items = Array.from(this.host.children).filter((el): el is HTMLElement =>
            el instanceof HTMLElement && (el.slot === 'actions' || el.slot === 'overflow'));
        const pinned = this.host.querySelector(':scope > [slot="more"]') !== null;
        if (!items.length && !pinned) {
            group.hidden = true;
            more.hidden = true;
            group.querySelector<PlatformPopover>('platform-popover')?.hide();
            return;
        }
        const style = getComputedStyle(group);
        const share = parseFloat(style.getPropertyValue('--action-share'));
        // Поиск занимает часть первой строки только на широких экранах.
        const tools = this.host.querySelector<HTMLElement>(':scope > [slot="tools"]');
        const inlineWidth = tools && getComputedStyle(tools).gridRowStart === '1' ? tools.offsetWidth : 0;
        const budget = Math.max(0, row.clientWidth - inlineWidth) * share;
        if (!budget) return;
        const gap = parseFloat(style.columnGap);
        // При переходе между компактным и полным видом меняется ширина подписей.
        if (this.share !== share) {
            this.widths = new WeakMap();
            this.share = share;
        }
        if (group.hidden) group.hidden = false;
        // Повторный замер скрытой команды нужен только при изменении её содержимого.
        for (const item of items) {
            if (item.slot === 'overflow' && !this.widths.has(item)) item.slot = 'actions';
        }
        const combined = (widths: number[]): number => widths.reduce(
            (sum, width) => width ? sum + (sum ? gap : 0) + width : sum, 0);
        const widths = items.map(item => {
            const cached = this.widths.get(item);
            if (item.slot === 'overflow' && cached !== undefined) return cached;
            const width = item instanceof HTMLSlotElement
                ? combined(item.assignedElements({ flatten: true }).map(child => child.getBoundingClientRect().width))
                : item.getBoundingClientRect().width;
            this.widths.set(item, width);
            return width;
        });
        const total = combined(widths);
        const overflow = pinned || total > budget;
        let used = overflow ? parseFloat(getComputedStyle(more).width) : 0;
        // Все чтения геометрии закончены. Стабильный ряд не меняет ни один слот.
        items.forEach((item, index) => {
            const width = widths[index];
            if (width) used += (used ? gap : 0) + width;
            const slot = width && overflow && used > budget ? 'overflow' : 'actions';
            if (slot !== item.slot) item.slot = slot;
        });
        if (more.hidden === overflow) more.hidden = !overflow;
        group.hidden = !overflow && total === 0;
        if (!overflow) group.querySelector<PlatformPopover>('platform-popover')?.hide();
    }
}
