/** Search tokens may match different fields in any order, including a visible reason. */
export function filterOptions<T>(options: T[], query: string, fields: (option: T) => (string | undefined)[]): T[] {
    const normalized = query.trim().toLowerCase();
    if (!normalized) return options;
    const terms = normalized.split(/\s+/);
    return options.filter(option => {
        const searchable = fields(option).join(' ').toLowerCase();
        return terms.every(term => searchable.includes(term));
    });
}

/** Keyboard cursor stays separate from the committed selection. */
export function nextOption(key: string, current: number, count: number): number {
    if (count === 0) return -1;
    if (key === 'Home') return 0;
    if (key === 'End') return count - 1;
    if (key === 'ArrowUp') return current <= 0 ? count - 1 : current - 1;
    if (key === 'ArrowDown') return (current + 1) % count;
    throw new RangeError(`Unsupported option key ${key}`);
}

/** Keep indexes aligned with the rendered list, even when every match is locked. */
export function nextSelectableOption(
    key: string, current: number, options: readonly { disabledReason?: string | undefined }[],
): number {
    let index = current >= options.length ? -1 : current;
    for (let i = 0; i < options.length; i++) {
        index = nextOption(key, index, options.length);
        if (!options[index]?.disabledReason) return index;
        if (key === 'Home') key = 'ArrowDown';
        if (key === 'End') key = 'ArrowUp';
    }
    return -1;
}

export function isOptionKey(event: KeyboardEvent, open: boolean): boolean {
    if (event.isComposing || event.ctrlKey || event.metaKey || event.shiftKey) return false;
    return event.key === 'ArrowUp' || event.key === 'ArrowDown'
        || (open && (event.key === 'Home' || event.key === 'End'));
}
