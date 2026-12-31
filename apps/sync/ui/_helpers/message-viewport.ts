import type {OpController} from '@platform/lib/base/use-resource.js';
import {css, html, nothing} from 'lit';
import {prefersReducedMotion} from '@platform/lib/utils/motion.js';
import type {LaneMessage} from './sync-day-grouping.js';

export const messageViewportStyles = css`
    .unread-jump {
        flex: none;
        align-self: center;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        min-width: 44px;
        min-height: 44px;
        gap: var(--space-1);
        padding: 0 var(--space-3);
        background: var(--accent);
        color: var(--text-on-accent);
        border: 1px solid currentColor;
        border-radius: var(--radius-full);
        box-shadow: var(--glass-shadow-medium);
        font: inherit;
        font-size: var(--text-sm);
        font-variant-numeric: tabular-nums;
        cursor: pointer;
    }
    .unread-jump:hover { background: var(--accent-hover); }
    .unread-jump:focus-visible { box-shadow: var(--focus-ring); }
`;

/** Each view owns its scroll position, even when both display the same channel. */
export class MessageViewport {
    private element: HTMLElement | null = null;
    private key = '';
    private following = true;
    private latest = '';
    private alignedTop = 0;
    private frame = 0;
    private readonly observer = new ResizeObserver(() => this.align());
    private readonly intersection = new IntersectionObserver(entries => {
        for (const entry of entries) if (entry.target === this.element && entry.isIntersecting) this.scheduleRead();
    });
    private readFrame = 0;
    private channelId = '';
    private threadId = '';
    private rendered = '';
    private attempted = '';
    private history = '';
    private inFlight = '';

    private readonly scheduleRead = () => {
        if (this.readFrame || !this.channelId || !this.rendered || this.inFlight
            || this.attempted === this.rendered || !this.following) return;
        this.readFrame = requestAnimationFrame(() => {
            this.readFrame = 0;
            const el = this.element;
            if (!el || !this.channelId || !this.rendered || !this.following || !el.isConnected
                || el.ownerDocument.visibilityState !== 'visible' || !el.clientHeight
                || el.scrollHeight - el.clientHeight - el.scrollTop > 1) return;
            const rect = el.getBoundingClientRect();
            if (rect.bottom <= 0 || rect.bottom > el.ownerDocument.documentElement.clientHeight + 1
                || rect.right <= 0 || rect.left >= el.ownerDocument.documentElement.clientWidth) return;
            const channel = this.channelId;
            const id = this.rendered;
            this.attempted = this.inFlight = id;
            void this.read.run({channel_id: channel, through_message_id: id, ...(this.threadId && {thread_id: this.threadId})}).then(() => {
                if (channel !== this.channelId || id !== this.inFlight) return;
                this.inFlight = '';
                if (this.rendered !== id) this.scheduleRead();
            });
        });
    };

    constructor(
        private readonly redraw: () => void,
        private readonly older: () => void,
        private readonly read: OpController,
    ) {}

    get scroll() { return this.element; }

    disconnect() {
        this.element?.removeEventListener('scroll', this.onScroll);
        this.element?.ownerDocument.removeEventListener('visibilitychange', this.scheduleRead);
        this.observer.disconnect();
        this.intersection.disconnect();
        cancelAnimationFrame(this.readFrame);
        this.readFrame = 0;
        this.channelId = this.rendered = this.attempted = this.inFlight = '';
        this.element = null;
        cancelAnimationFrame(this.frame);
        this.frame = 0;
        this.latest = '';
        this.alignedTop = 0;
        this.following = true;
    }

    bind(element: HTMLElement | null, key: string, rows: readonly LaneMessage[], channelId: string, history: string | null, threadId = '', viewer = '') {
        const opened = element !== this.element || key !== this.key;
        if (opened) {
            this.disconnect();
            this.key = key;
            this.element = element;
            if (element) {
                this.observer.observe(element);
                this.intersection.observe(element);
                element.ownerDocument.addEventListener('visibilitychange', this.scheduleRead);
                element.addEventListener('scroll', this.onScroll, {passive: true});
            }
        }
        this.threadId = threadId;
        const switched = channelId !== this.channelId;
        if (switched) {
            this.channelId = channelId;
            this.inFlight = '';
        }
        const refreshed = this.history !== history;
        this.history = history ?? '';
        if (refreshed && this.read.error) this.attempted = '';
        let committed: LaneMessage | undefined;
        for (let i = rows.length - 1; i >= 0; i--) {
            const row = rows[i];
            if (row && !row._pending && !row._error && (!threadId || (row.thread_id === threadId && row.sender?.user_id !== viewer))) {
                committed = row;
                break;
            }
        }
        const changed = this.rendered !== (committed?.message_id ?? '');
        this.rendered = committed?.message_id ?? '';
        if (!element || !this.following) return;
        const latest = rows.at(-1)?.message_id ?? '';
        if (refreshed && this.read.error) this.scheduleRead();
        if (switched || opened || latest !== this.latest || changed) {
            this.latest = latest;
            this.align();
            // The child bubbles finish their own Lit update after the parent.
            if (!this.frame) this.frame = requestAnimationFrame(() => { this.frame = 0; this.align(); });
        }
    }

    /** A targeted jump must win over the pending initial alignment and read frame. */
    reveal(target: Element) {
        const el = this.element;
        if (!el || !el.contains(target)) return;
        target.scrollIntoView({behavior: 'instant', block: 'center'});
        this.onScroll();
    }

    private align() {
        const el = this.element;
        if (!el || !this.following) return;
        // A delayed resize or child update must never undo a scroll towards older rows.
        if (el.scrollTop < this.alignedTop && el.scrollHeight - el.clientHeight - el.scrollTop >= 50) return;
        el.scrollTop = el.scrollHeight;
        this.alignedTop = el.scrollTop;
        this.scheduleRead();
    }

    private readonly onScroll = () => {
        const el = this.element;
        if (!el) return;
        // Layout can still grow between the first assignment and its scroll event.
        const following = el.scrollHeight - el.clientHeight - el.scrollTop < 50
            || (this.following && this.alignedTop === el.scrollTop);
        if (following !== this.following) {
            this.following = following;
            this.redraw();
        }
        if (following) this.scheduleRead();
        if (el.scrollTop <= 60) this.older();
    };

    private readonly jump = () => {
        const el = this.element;
        if (el) el.scrollTo({top: el.scrollHeight, behavior: prefersReducedMotion() ? 'instant' : 'smooth'});
    };

    button(rows: readonly LaneMessage[], key: string, label: (count: number) => string) {
        if (this.following || this.key !== key) return nothing;
        const boundary = rows.findIndex(row => row.message_id === this.latest);
        const count = boundary < 0 ? 0 : rows.length - boundary - 1;
        const text = label(count);
        return html`<button type="button" class="unread-jump" @click=${this.jump} title=${text} aria-label=${text}>
            ${count ? html`<span>${count}</span>` : nothing}
            <platform-icon name="arrow-down" size="18"></platform-icon>
        </button>`;
    }
}
