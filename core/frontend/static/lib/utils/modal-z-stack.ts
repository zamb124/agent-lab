/**
 * Монотонный стек z-index для модальных слоёв.
 * Каждый вызов nextModalLayerZIndex() при открытии даёт значение выше предыдущего
 * и выше статических токенов (--z-modal, --z-notification-panel и т.д.).
 */

import type { ReactiveControllerHost } from 'lit';
import { deepActiveElement } from './focus.js';

interface LayerHost extends HTMLElement, ReactiveControllerHost {
    open: boolean;
    closing?: boolean;
    capturesModalInput?: boolean;
    restoreFocus?: boolean;
}

interface Layer {
    host: LayerHost;
    modal: boolean;
    dismiss: () => void;
    trigger: Element | null;
}

function containsFocus(host: HTMLElement, active: Element | null): boolean {
    for (let current = active; current; ) {
        if (current === host) return true;
        const root = current.getRootNode();
        current = current.assignedSlot ?? current.parentElement ?? (root instanceof ShadowRoot ? root.host : null);
    }
    return false;
}

/** Порядок принадлежит документу. Данные формы и её результат остаются в существующем стеке. */
class DocumentLayers {
    private readonly layers: Layer[] = [];
    private readonly observers = new Set<(open: boolean) => void>();

    private readonly escapeOwners = new WeakMap<KeyboardEvent, Layer>();
    private readonly blocked = new Set<HTMLElement>();

    private readonly doc: Document;

    constructor(doc: Document) {
        this.doc = doc;
    }

    get active(): boolean {
        return this.layers.length > 0;
    }

    observe(listener: (open: boolean) => void): () => void {
        this.observers.add(listener);
        listener(this.active);
        return () => this.observers.delete(listener);
    }

    private readonly rememberEscape = (event: KeyboardEvent): void => {
        const top = this.layers.at(-1);
        if (top && event.key === 'Escape') this.escapeOwners.set(event, top);
    };

    owns(host: HTMLElement): boolean {
        const top = this.layers.at(-1);
        return top?.host === host && top.host.open && !top.host.closing;
    }

    private updateBoundary(): void {
        const modal = this.layers.map(layer => layer.modal).lastIndexOf(true);
        const roots = modal === -1 ? [] : this.layers.slice(modal).map(layer => layer.host);
        const next = new Set<HTMLElement>();
        if (roots.length) {
            // Keep the active branch and child portals reachable, even across shadow boundaries.
            for (const target of roots) {
                if (roots.some(root => root !== target && containsFocus(root, target))) continue;
                let node: Element | null = target;
                while (node && node !== this.doc.body) {
                    const parent: ParentNode | null = node.parentNode;
                    if (!parent) break;
                    for (const sibling of parent.children) {
                        if (!(sibling instanceof HTMLElement) || sibling === node || sibling.matches('style, link, script, [aria-live]')) continue;
                        if (roots.some(root => containsFocus(sibling, root))) continue;
                        // Preserve the shell's live region when the dialog is portalled to body.
                        const background = sibling.shadowRoot?.querySelector<HTMLElement>('[data-modal-background]') ?? sibling;
                        if (!background.inert || this.blocked.has(background)) next.add(background);
                    }
                    node = parent instanceof ShadowRoot ? parent.host : node.parentElement;
                }
            }
        }
        for (const node of this.blocked) {
            if (!next.has(node)) {
                node.inert = false;
                this.blocked.delete(node);
            }
        }
        for (const node of next) {
            if (!this.blocked.has(node)) {
                node.inert = true;
                this.blocked.add(node);
            }
        }
        this.doc.documentElement.toggleAttribute('data-modal-open', modal !== -1);
    }

    private readonly onEscape = (event: KeyboardEvent): void => {
        if (event.key !== 'Escape' || event.defaultPrevented || event.isComposing) return;
        event.preventDefault();
        if (!event.repeat && this.escapeOwners.get(event) === this.layers.at(-1)) this.dismissTop();
    };

    private readonly dismissTop = (): void => {
        const layer = this.layers.at(-1);
        if (layer?.host.open && !layer.host.closing) layer.dismiss();
    };

    add(host: LayerHost, dismiss: () => void, modal: boolean): () => void {
        const layer = { host, dismiss, modal, trigger: deepActiveElement(this.doc) };
        this.layers.push(layer);
        this.updateBoundary();
        if (this.layers.length === 1) {
            this.doc.addEventListener('keydown', this.rememberEscape, true);
            this.doc.addEventListener('keydown', this.onEscape);
            this.doc.defaultView?.addEventListener('linnex-back', this.dismissTop);
            for (const notify of this.observers) notify(true);
        }
        return () => this.remove(layer);
    }

    private remove(layer: Layer): void {
        const index = this.layers.indexOf(layer);
        if (index < 0) return;
        this.layers.splice(index, 1);
        this.updateBoundary();
        if (!this.layers.length) {
            this.doc.removeEventListener('keydown', this.rememberEscape, true);
            this.doc.removeEventListener('keydown', this.onEscape);
            this.doc.defaultView?.removeEventListener('linnex-back', this.dismissTop);
            for (const notify of this.observers) notify(false);
        }
        if (index !== this.layers.length || layer.host.restoreFocus === false) return;
        const active = deepActiveElement(this.doc);
        if (active && active !== this.doc.body && !containsFocus(layer.host, active)) return;
        const trigger = layer.trigger;
        if (trigger instanceof HTMLElement && trigger.isConnected && trigger !== this.doc.body) {
            trigger.focus({ preventScroll: true });
        }
        if (deepActiveElement(this.doc) === this.doc.body) {
            this.layers.at(-1)?.host.shadowRoot?.querySelector<HTMLElement>('[role="dialog"]')?.focus({ preventScroll: true });
        }
    }
}

const documents = new WeakMap<Document, DocumentLayers>();

function layersFor(doc: Document): DocumentLayers {
    let layers = documents.get(doc);
    if (!layers) {
        layers = new DocumentLayers(doc);
        documents.set(doc, layers);
    }
    return layers;
}

/** Document shortcuts must yield to the top dialog or popover, regardless of listener order. */
export function hasOpenModalLayer(doc: Document): boolean {
    return layersFor(doc).active;
}

export function observeModalLayers(doc: Document, listener: (open: boolean) => void): () => void {
    return layersFor(doc).observe(listener);
}

export function ownsModalDismiss(host: HTMLElement): boolean {
    return layersFor(host.ownerDocument).owns(host);
}

/** Закрывающаяся панель продолжает поглощать Back/Escape до завершения выхода. */
export function trackModalLayer(host: LayerHost, dismiss: () => void, kind: 'dialog' | 'popover'): void {
    let release: (() => void) | undefined;
    const sync = (): void => {
        if (!host.isConnected || host.capturesModalInput === false || !(host.open || host.closing)) {
            release?.();
            release = undefined;
        } else if (!release) {
            release = layersFor(host.ownerDocument).add(host, dismiss, kind === 'dialog');
        }
    };
    host.addController({
        hostUpdated() {
            const entering = !release;
            sync();
            if (entering && kind === 'dialog' && ownsModalDismiss(host) && !containsFocus(host, deepActiveElement(host.ownerDocument))) {
                host.shadowRoot?.querySelector<HTMLElement>('[role="dialog"][tabindex]')?.focus({ preventScroll: true });
            }
        },
        hostConnected() {
            if (host.open && !release) host.requestUpdate();
        },
        hostDisconnected() {
            if (!host.isConnected) sync();
        },
    });
}


function readCssInt(root: Element, prop: string, fallback: number): number {
    const raw = getComputedStyle(root).getPropertyValue(prop).trim();
    const n = parseInt(raw, 10);
    return Number.isFinite(n) ? n : fallback;
}

function stackFloor() {
    if (typeof document === 'undefined') {
        return 30000;
    }
    const root = document.documentElement;
    return Math.max(
        readCssInt(root, '--z-notification-panel', 30000),
        readCssInt(root, '--z-max', 9999),
        readCssInt(root, '--z-tooltip', 1200),
        readCssInt(root, '--z-modal', 1000),
    );
}

let _seq: number | null = null;

/**
 * Z-index слоя портала тултипов CodeMirror на `document.body`. Должен быть выше любого
 * `glass-modal` (`nextModalLayerZIndex` растёт от stackFloor). Значение из `--z-editor-body-portal`
 * в tokens.css; при отсутствии вычисленного числа — stackFloor + 10000.
 *
 * @returns {number}
 */
export function editorBodyPortalZIndex() {
    if (typeof document === 'undefined') {
        return stackFloor() + 10000;
    }
    const doc = document.documentElement;
    const probe = document.createElement('div');
    probe.style.cssText =
        'position:absolute;visibility:hidden;pointer-events:none;width:0;height:0;z-index:var(--z-editor-body-portal)';
    doc.appendChild(probe);
    const computed = getComputedStyle(probe).zIndex;
    probe.remove();
    const n = parseInt(computed, 10);
    if (Number.isFinite(n)) {
        return n;
    }
    return stackFloor() + 10000;
}

/**
 * @returns {number}
 */
export function nextModalLayerZIndex() {
    if (_seq === null) {
        _seq = stackFloor();
    }
    _seq += 1;
    return _seq;
}
