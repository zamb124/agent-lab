/**
 * DOM-фикстуры браузерных спеков: fail-closed доступ к shadow DOM и querySelector.
 */

export function shadow(el: Element): ShadowRoot {
    const root = el.shadowRoot;
    if (root === null) {
        throw new Error(`shadow: ${el.tagName} has no shadowRoot`);
    }
    return root;
}

/**
 * Граница DOM-фикстуры: компонентные члены и DOM-поля доступны через index signature.
 * Production-контракты не ослабляются — тип живёт только в браузерных спеках.
 */
export type TestEl = HTMLElement & { [key: string]: any };

export function qs<T extends Element = TestEl>(root: ParentNode, selector: string): T {
    const el = root.querySelector(selector);
    if (el === null) {
        throw new Error(`qs: no element for "${selector}"`);
    }
    return el as T;
}

export function q<T extends Element = TestEl>(root: ParentNode, selector: string): T | null {
    return root.querySelector(selector) as T | null;
}

export function qsa<T extends Element = TestEl>(root: ParentNode, selector: string): T[] {
    return Array.from(root.querySelectorAll(selector)) as T[];
}

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';

export async function loadStylesheet(href: string): Promise<void> {
    const existing = document.querySelector<HTMLLinkElement>(`link[rel="stylesheet"][href="${href}"]`);
    if (existing?.sheet) return;
    const link = existing ?? document.createElement('link');
    await new Promise<void>((resolve, reject) => {
        link.addEventListener('load', () => resolve(), { once: true });
        link.addEventListener('error', () => {
            link.remove();
            reject(new Error(`Failed to load stylesheet: ${href}`));
        }, { once: true });
        if (!existing) {
            link.rel = 'stylesheet';
            link.href = href;
            document.head.appendChild(link);
        }
    });
}

// A loaded token sheet can still render fallback glyphs until the first layout.
async function loadTokens(): Promise<void> {
    await loadStylesheet(TOKENS_HREF);
    const styles = getComputedStyle(document.documentElement);
    // The platform sheet imports Flow UI. A second link would hide a broken import.
    if (!styles.getPropertyValue('--flow-ui-space-1').trim()) throw new Error('Missing Flow UI tokens');
    const sans = styles.getPropertyValue('--font-sans').trim();
    const faces = await document.fonts.load(`1em ${sans}`);
    if (!faces.length) throw new Error(`Missing platform font: ${sans}`);
}

let tokensReady: Promise<void> | undefined;

export function ensureTokensLoaded(): Promise<void> {
    return tokensReady ??= loadTokens();
}

/** Дождаться конца CSS-анимаций элемента: геометрию меряем после enter-анимации, а не на её первом кадре. */
export async function settleAnimations(el: Element): Promise<void> {
    await Promise.all(el.getAnimations().map((animation) => animation.finished));
}

/** The popover fades on its host and moves on the surface inside its shadow root. */
export async function settlePopover(popover: Element): Promise<void> {
    await settleAnimations(popover);
    await settleAnimations(qs(shadow(popover), '[part="surface"]'));
}

/** Reach the native search input so tests exercise the same events as typing. */
export function searchControl(host: Element | null | undefined): HTMLInputElement | null {
    const field = host?.matches('platform-field') ? host : host?.shadowRoot?.querySelector('platform-field');
    return field?.shadowRoot?.querySelector('platform-field-string')?.shadowRoot?.querySelector('input') ?? null;
}
