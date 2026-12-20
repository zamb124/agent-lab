/** The actual target of keyboard input, including nested Lit components. */
export function deepActiveElement(doc: Document): Element | null {
    let target = doc.activeElement;
    while (target?.shadowRoot?.activeElement) target = target.shadowRoot.activeElement;
    return target;
}
