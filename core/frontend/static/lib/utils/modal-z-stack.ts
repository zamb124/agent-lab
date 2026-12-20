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
}

interface Layer {
    host: LayerHost;
    dismiss: () => void;
    trigger: Element | null;
}

/** Порядок принадлежит документу. Данные формы и её результат остаются в существующем стеке. */
class DocumentLayers {
    private readonly layers: Layer[] = [];
    private readonly observers = new Set<(open: boolean) => void>();

    private readonly doc: Document;

    constructor(doc: Document) {
        this.doc = doc;
    }

    observe(listener: (open: boolean) => void): () => void {
        this.observers.add(listener);
        listener(this.layers.length > 0);
        return () => this.observers.delete(listener);
    }

    private readonly onEscape = (event: KeyboardEvent): void => {
        if (event.key !== 'Escape' || event.defaultPrevented || event.isComposing) return;
        event.preventDefault();
        if (!event.repeat) this.dismissTop();
    };

    private readonly dismissTop = (): void => {
        const layer = this.layers.at(-1);
        if (layer?.host.open && !layer.host.closing) layer.dismiss();
    };

    add(host: LayerHost, dismiss: () => void): () => void {
        const layer = { host, dismiss, trigger: deepActiveElement(this.doc) };
        this.layers.push(layer);
        if (this.layers.length === 1) {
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
        if (!this.layers.length) {
            this.doc.removeEventListener('keydown', this.onEscape);
            this.doc.defaultView?.removeEventListener('linnex-back', this.dismissTop);
            for (const notify of this.observers) notify(false);
        }
        if (index !== this.layers.length) return;
        const active = this.doc.activeElement;
        if (active && active !== this.doc.body && active !== layer.host && !layer.host.contains(active)) return;
        const trigger = layer.trigger;
        if (trigger instanceof HTMLElement && trigger.isConnected && trigger !== this.doc.body) {
            trigger.focus({ preventScroll: true });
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

export function observeModalLayers(doc: Document, listener: (open: boolean) => void): () => void {
    return layersFor(doc).observe(listener);
}

/** Закрывающаяся панель продолжает поглощать Back/Escape до завершения выхода. */
export function trackModalLayer(host: LayerHost, dismiss: () => void): void {
    let release: (() => void) | undefined;
    const sync = (): void => {
        if (!host.isConnected || !(host.open || host.closing)) {
            release?.();
            release = undefined;
        } else if (!release) {
            release = layersFor(host.ownerDocument).add(host, dismiss);
        }
    };
    host.addController({ hostConnected: sync, hostUpdated: sync, hostDisconnected: sync });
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
        readCssInt(root, '--z-toast', 1100),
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
