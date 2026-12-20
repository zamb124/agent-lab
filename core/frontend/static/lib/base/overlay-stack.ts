/** DOM и выход из стека общие. Регистрация, идентификаторы и события принадлежат типу слоя. */
import type { ReactiveController } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import type { ModalStackItem } from '../events/reducers/modals.js';
import type { BottomSheetItem } from '../events/reducers/bottom_sheets.js';
import type { SelectController } from '../events/select-controller.js';
import { waitForPlatformMotion } from '../utils/motion.js';

interface StackElement extends HTMLElement {
    open?: boolean;
    closing?: boolean;
    requestPlatformClose?: () => Promise<void>;
}

export class OverlayStack<Item extends ModalStackItem | BottomSheetItem> implements ReactiveController {
    private readonly host: PlatformElement;
    private readonly stack: SelectController<Item[]>;
    private readonly createLayer: (item: Item) => StackElement;
    private readonly closed: (id: string) => void;
    private readonly mounted = new Map<string, StackElement>();
    private readonly closingLayers = new WeakSet<StackElement>();

    constructor(
        host: PlatformElement,
        stack: SelectController<Item[]>,
        createLayer: (item: Item) => StackElement,
        closed: (id: string) => void,
    ) {
        this.host = host;
        this.stack = stack;
        this.createLayer = createLayer;
        this.closed = closed;
        host.addController(this);
    }

    hostConnected(): void {
        if (this.host.hasUpdated) this.host.requestUpdate();
    }

    hostDisconnected(): void {
        // Перенесённые в body узлы не отключатся вместе с владельцем автоматически.
        if (!this.host.isConnected) {
            for (const node of Array.from(this.mounted.values()).reverse()) node.remove();
            this.mounted.clear();
        }
    }

    hostUpdated(): void {
        if (!this.host.isConnected) return;
        const items = this.stack.value;
        const wanted = new Set(items.map(item => item.id));
        for (const [id, node] of this.mounted) {
            if (wanted.has(id)) continue;
            this.mounted.delete(id);
            node.remove();
        }
        for (const item of items) {
            const existing = this.mounted.get(item.id);
            const node = existing ?? this.createLayer(item);
            if (!item.closing) Object.assign(node, item.props);
            node.closing = item.closing === true;
            node.open = !node.closing;
            if (!existing) {
                this.mounted.set(item.id, node);
                this.host.appendChild(node);
            }
            if (node.closing && !this.closingLayers.has(node)) void this.finishClose(item.id, node);
        }
    }

    private async finishClose(id: string, node: StackElement): Promise<void> {
        this.closingLayers.add(node);
        try {
            if (node.requestPlatformClose) {
                await node.requestPlatformClose();
            } else {
                if (node instanceof PlatformElement) await node.updateComplete;
                await waitForPlatformMotion(node);
            }
        } finally {
            this.closingLayers.delete(node);
        }
        if (this.mounted.get(id) !== node || !this.host.isConnected) return;
        if (this.stack.value.some(item => item.id === id && item.closing)) this.closed(id);
    }
}
