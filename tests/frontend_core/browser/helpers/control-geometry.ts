import { qs, shadow } from './dom.js';
import { expect } from './render.js';

export function expectControlSpacing(controls: Element[], gap: number): void {
    const boxes = controls.map(control => control.getBoundingClientRect());
    for (const [index, a] of boxes.entries()) {
        for (const b of boxes.slice(index + 1)) {
            const distance = Math.max(a.left - b.right, b.left - a.right, a.top - b.bottom, b.top - a.bottom);
            expect(distance, `spacing between controls at ${a.left}, ${b.left}`).to.be.at.least(gap - 0.5);
        }
    }
}

export function expectToolbarGeometry(controls: Element[]): void {
    expect(controls.length).to.be.greaterThan(1);
    const first = controls[0]!.getBoundingClientRect();
    expect(first.height).to.be.greaterThan(0);
    const rows: number[] = [];
    for (const control of controls) {
        const rect = control.getBoundingClientRect();
        const center = rect.top + rect.height / 2;
        const row = rows.find(y => Math.abs(center - y) < first.height / 2);
        if (row === undefined) rows.push(center);
        else expect(center, 'vertical center').to.be.closeTo(row, 0.5);
        expect(rect.height, 'outer height').to.be.closeTo(first.height, 0.5);
        expect(getComputedStyle(control).borderRadius).to.equal('9999px');
        const root = control.getRootNode();
        if (root instanceof ShadowRoot && root.host.hasAttribute('icon-only')) {
            expect(rect.width, 'icon width').to.be.closeTo(rect.height, 0.5);
        }
    }
}

/** Compare the actual buttons, including commands wrapped in a help hint. */
export function expectModalActions(root: ShadowRoot, expectedCommands: number): void {
    const header = qs(root, '.header-buttons');
    const commands = Array.from(header.querySelectorAll('platform-button[icon-only]'),
        host => qs(shadow(host), 'button'));
    expect(commands.length).to.equal(expectedCommands);
    const controls = [...commands, ...header.querySelectorAll('.header-btn')];
    expectToolbarGeometry(controls);
    expectControlSpacing(controls, 4);
}
