/** Keep the physical Save shortcut available with a non-Latin keyboard layout. */
export function recordShortcut(event: KeyboardEvent): 'save' | 'submit' | null {
    if (event.defaultPrevented || event.isComposing || event.altKey || event.shiftKey
        || !(event.ctrlKey || event.metaKey)) return null;
    if (event.key === 'Enter') return 'submit';
    return event.code === 'KeyS' || event.key.toLowerCase() === 's' ? 'save' : null;
}
