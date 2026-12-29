import { prefersReducedMotion } from './motion.js';

/** Follow a growing feed without stealing the viewport from someone reading history. */
export class FeedScroll {
    private readonly sizes = new ResizeObserver(() => {
        this.measureHistory();
        this.follow();
    });
    private width = 0;
    private lastGroup: Element | null = null;
    private following = false;
    private target: number | null = null;
    private position = 0;
    private previousTop = 0;
    private height = 0;

    constructor(readonly viewport: HTMLElement, private readonly content: Element) {
        this.sizes.observe(viewport);
        this.sizes.observe(content);
        viewport.addEventListener('scroll', this.onScroll);
        viewport.addEventListener('wheel', this.onWheel, { passive: true });
    }

    disconnect() {
        this.sizes.disconnect();
        this.viewport.removeEventListener('scroll', this.onScroll);
        this.viewport.removeEventListener('wheel', this.onWheel);
        this.pause();
    }

    /** Opening history is instant. A first live message can arrive while the greeting is visible. */
    open(smooth: boolean) {
        this.width = 0;
        this.measureHistory();
        this.following = true;
        this.target = null;
        this.position = this.viewport.scrollTop;
        this.follow(!smooth);
    }

    pause() {
        this.following = false;
        if (this.target !== null) {
            this.viewport.scrollTo({ top: this.viewport.scrollTop, behavior: 'instant' });
            this.target = null;
        }
    }

    beforeRender() {
        this.previousTop = this.viewport.scrollTop;
    }

    afterRender() {
        // WKWebView can clamp scrollTop while Lit replaces a long Markdown reply.
        // Restore only the displacement inside this synchronous render, before
        // its scroll event can be mistaken for the reader scrolling up.
        const feed = this.viewport;
        if (feed.scrollTop >= this.previousTop - 1) return;
        this.target = null;
        feed.scrollTo({ top: this.previousTop, behavior: 'instant' });
        this.position = feed.scrollTop;
        this.follow();
    }

    // Give offscreen groups their actual height before skipping layout. An estimate
    // shifts the scrollbar as old replies come into view. Always lay out the tail.
    private measureHistory() {
        const last = this.content.lastElementChild;
        const width = this.viewport.clientWidth;
        if (!width || (width === this.width && last === this.lastGroup)) return;
        const groups = Array.from(this.content.children).filter((el): el is HTMLElement => el instanceof HTMLElement);
        for (const group of groups) {
            if (group === last || width !== this.width) {
                group.style.removeProperty('content-visibility');
                group.style.removeProperty('contain-intrinsic-block-size');
            }
        }
        this.width = width;
        this.lastGroup = last;
        const history = groups.filter(group => group !== last && !group.style.contentVisibility);
        const heights = history.map(group => group.getBoundingClientRect().height);
        history.forEach((group, i) => {
            group.style.containIntrinsicBlockSize = `auto ${heights[i]}px`;
            group.style.contentVisibility = 'auto';
        });
    }

    private follow(instant = false) {
        const feed = this.viewport;
        if (!this.following || !feed.clientHeight) return;
        this.height = feed.clientHeight;
        const bottom = Math.max(0, feed.scrollHeight - this.height);
        if (instant || prefersReducedMotion()) {
            this.target = null;
            feed.scrollTo({ top: bottom, behavior: 'instant' });
            this.position = feed.scrollTop;
            return;
        }
        // Keep one native scroll in flight. Restarting it for each token keeps
        // the viewport in the first few pixels of the easing curve.
        if (this.target !== null && feed.scrollTop < this.target - 1 && this.target <= bottom) return;
        this.target = null;
        if (bottom - feed.scrollTop <= 1) return;
        this.target = bottom;
        feed.scrollTo({ top: bottom, behavior: 'smooth' });
    }

    private readonly onWheel = (event: WheelEvent) => {
        if (event.deltaY < 0 && this.target !== null && !event.ctrlKey) this.pause();
    };

    private readonly onScroll = () => {
        const feed = this.viewport;
        const bottom = Math.max(0, feed.scrollHeight - feed.clientHeight);
        const top = Math.min(bottom, Math.max(0, feed.scrollTop));
        const up = Math.min(bottom, this.position) - top;
        // A delayed scroll event during keyboard/composer resize may reflect
        // the old viewport. Growth below the reader is never upward input.
        const resized = this.height !== feed.clientHeight;
        this.height = feed.clientHeight;
        this.position = top;
        if (bottom - top <= 1) {
            this.following = true;
            this.target = null;
        } else if (up > 0) {
            if (resized && up < 48) this.follow(true);
            else this.pause();
        } else if (this.target !== null && top >= this.target - 1) {
            this.follow();
        }
    };
}
