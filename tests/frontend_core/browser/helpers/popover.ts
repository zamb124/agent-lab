import { elementUpdated, expect, nextFrame, oneEvent } from './render.js';

/** PlatformPopover starts tracking outside presses on the first frame after opening. */
export async function dismissPopoverOutside(popover: HTMLElement): Promise<void> {
    await elementUpdated(popover);
    await nextFrame();
    expect(popover.matches(':popover-open')).to.be.true;

    const dismissed = oneEvent(popover, 'popover-dismiss');
    document.body.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, composed: true }));
    const event = await dismissed;
    expect((event as CustomEvent).detail.reason).to.equal('outside');
}
