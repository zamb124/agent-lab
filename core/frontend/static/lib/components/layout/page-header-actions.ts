import type { PlatformPopover } from '../platform-popover.js';

/**
 * Одна группа действий в порядке приоритета. Смена слота сохраняет саму кнопку,
 * обработчики, disabled и связь с владельцем шаблона.
 */
export class PageHeaderActions {
    private readonly changes = new MutationObserver(() => this.fit());
    private readonly size = new ResizeObserver(() => this.fit());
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
            attributes: true, attributeFilter: ['hidden', 'class', 'style', 'disabled', 'aria-label'],
        });
        this.fit();
    }

    private readonly onSlotChange = (): void => this.fit();

    disconnect(): void {
        this.host.removeEventListener('slotchange', this.onSlotChange);
        this.size.disconnect();
        this.changes.disconnect();
    }

    /** Сначала измеряем весь ряд. Бюджет на троеточие нужен только при переполнении. */
    fit(): void {
        const { row, group, more } = this;
        if (!row || !group || !more || !this.host.isConnected) return;
        const items = Array.from(this.host.children).filter((el): el is HTMLElement =>
            el instanceof HTMLElement && (el.slot === 'actions' || el.slot === 'overflow'));
        const pinned = this.host.querySelector(':scope > [slot="more"]') !== null;
        for (const item of items) {
            if (item.slot === 'overflow') item.slot = 'actions';
        }
        group.hidden = false;
        const style = getComputedStyle(group);
        const share = parseFloat(style.getPropertyValue('--action-share'));
        const budget = share ? row.getBoundingClientRect().width * share : Infinity;
        const gap = parseFloat(style.columnGap) || 0;
        const combined = (widths: number[]): number => widths.reduce(
            (sum, width) => width ? sum + (sum ? gap : 0) + width : sum, 0);
        const widths = items.map(item => item instanceof HTMLSlotElement
            ? combined(item.assignedElements({ flatten: true }).map(child => child.getBoundingClientRect().width))
            : item.getBoundingClientRect().width);
        const total = combined(widths);
        more.hidden = !pinned && total <= budget;
        if (!more.hidden) {
            let used = more.getBoundingClientRect().width;
            let full = false;
            items.forEach((item, index) => {
                const width = widths[index];
                if (!width) return;
                used += gap + width;
                full = full || used > budget;
                if (full) item.slot = 'overflow';
            });
        }
        group.hidden = more.hidden && total === 0;
        if (more.hidden) group.querySelector<PlatformPopover>('platform-popover')?.hide();
    }
}
