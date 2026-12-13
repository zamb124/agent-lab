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
        this.changes.observe(this.host, {
            subtree: true, childList: true, characterData: true,
            attributes: true, attributeFilter: ['hidden', 'class', 'style', 'disabled', 'aria-label'],
        });
        this.fit();
    }

    disconnect(): void {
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
        const gap = parseFloat(style.columnGap);
        const widths = items.map(item => item instanceof HTMLSlotElement
            ? item.assignedElements({ flatten: true }).reduce((sum, child) => sum + child.getBoundingClientRect().width, 0)
            : item.getBoundingClientRect().width);
        const total = widths.reduce((sum, width) => width ? sum + width + gap : sum, -gap);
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
        group.hidden = more.hidden && !widths.some(width => width > 0);
        if (more.hidden) group.querySelector<PlatformPopover>('platform-popover')?.hide();
    }
}
