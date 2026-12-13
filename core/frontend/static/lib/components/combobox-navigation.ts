/** Keyboard cursor stays separate from the committed selection. */
export function nextOption(key: string, current: number, count: number): number {
    if (count === 0) return -1;
    if (key === 'Home') return 0;
    if (key === 'End') return count - 1;
    if (key === 'ArrowUp') return current <= 0 ? count - 1 : current - 1;
    if (key === 'ArrowDown') return (current + 1) % count;
    throw new RangeError(`Unsupported option key ${key}`);
}

export function isOptionKey(event: KeyboardEvent, open: boolean): boolean {
    if (event.isComposing || event.ctrlKey || event.metaKey || event.shiftKey) return false;
    return event.key === 'ArrowUp' || event.key === 'ArrowDown'
        || (open && (event.key === 'Home' || event.key === 'End'));
}
