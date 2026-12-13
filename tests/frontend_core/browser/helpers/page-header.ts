/** Заголовок в штатном page-header, напрямую или в оболочке страницы. */
export function headerTitle(selector: string): HTMLElement | null {
    const host = document.querySelector(selector);
    const header = host?.matches('page-header') ? host : host?.shadowRoot?.querySelector('page-header');
    const title = header?.shadowRoot?.querySelector('h1.title');
    return title instanceof HTMLElement ? title : null;
}

export function titleOf(selector: string): HTMLElement {
    const title = headerTitle(selector);
    if (!title) throw new Error(`${selector} title required`);
    return title;
}

export function metrics(node: HTMLElement) {
    const style = getComputedStyle(node);
    return { size: style.fontSize, weight: style.fontWeight, tracking: style.letterSpacing };
}

export function inset(title: HTMLElement, islandSelector: string): number {
    const island = document.querySelector(islandSelector);
    if (!(island instanceof HTMLElement)) throw new Error(`${islandSelector} required`);
    return Math.round(title.getBoundingClientRect().left - island.getBoundingClientRect().left);
}
