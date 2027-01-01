import type { PlatformElement } from '@platform/lib/platform-element/index.js';

// Keep independent measurements for a side inspector and a bottom drawer. Only
// the user's drag changes the preferred size, so leaving fullscreen is reversible.
export class DebugPanelLayout {
    private element?: Element | undefined;
    private width = 0;
    private height = 0;
    private preferred: Partial<Record<'right' | 'bottom', number>> = {};
    private expanded = false;

    constructor(private readonly host: PlatformElement) {}

    private readonly observer = new ResizeObserver(([entry]) => {
        if (!entry?.contentRect.width || !entry.contentRect.height) return;
        this.width = Math.round(entry.contentRect.width);
        this.height = Math.round(entry.contentRect.height);
        if (!entry.target.hasAttribute('collapsed')) this.host.requestUpdate();
    });

    readonly observe = (element?: Element) => {
        this.observer.disconnect();
        this.element = element;
        if (element) this.observer.observe(element);
    };

    // The first pause can arrive before ResizeObserver delivers its first frame.
    measure() {
        if (this.width || !this.element) return;
        this.width = this.element.clientWidth;
        this.height = this.element.clientHeight;
    }

    get side(): 'right' | 'bottom' { return this.width >= 736 ? 'right' : 'bottom'; }
    get min() { return this.side === 'right' ? 232 : Math.min(112, Math.floor(this.height / 2)); }
    get max() {
        return this.side === 'right' ? this.width - 240 : Math.max(this.min, this.height - 112);
    }

    private get normal() {
        const initial = this.side === 'right'
            ? Math.min(368, Math.max(308, this.width * 0.32))
            : Math.min(224, this.height * 0.36);
        return Math.max(this.min, Math.min(this.max, this.preferred[this.side] ?? Math.round(initial)));
    }

    get size() { return this.expanded ? this.max : this.normal; }
    get maximized() { return this.size === this.max; }

    readonly resize = (event: CustomEvent<{size: number}>) => {
        const {size} = event.detail;
        const update = this.maximized !== (size === this.max);
        this.expanded = false;
        this.preferred[this.side] = size;
        if (update) this.host.requestUpdate();
    };

    readonly toggle = (event: Event) => {
        event.preventDefault();
        event.stopPropagation();
        const restore = this.maximized;
        if (restore && this.normal === this.max) delete this.preferred[this.side];
        this.expanded = !restore;
        this.host.requestUpdate();
    };
}
