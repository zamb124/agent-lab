export const memoryCatalogEntry = '/memory';

/** One-shot entry points. Only the destination decides what the form can preselect. */
export const memoryBankEntry = '/namespaces?create=memory';
export const memoryKeyEntry = '/api-keys?create=memory';

export function consumeMemoryEntry(): boolean {
    const url = new URL(location.href);
    if (url.searchParams.get('create') !== 'memory') return false;
    url.searchParams.delete('create');
    history.replaceState(history.state, '', url);
    return true;
}
