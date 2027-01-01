import { expect } from './render.js';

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
