import { setViewport } from '@web/test-runner-commands';
import { expect, nextFrame } from '../helpers/render.js';
import '@platform/lib/utils/viewport-app-vh.js';

describe('экранная клавиатура в WKWebView', () => {
    it('распознаёт повторное открытие даже при временном уменьшении innerHeight', async () => {
        const viewport = window.visualViewport;
        if (!viewport) throw new Error('visual viewport required');
        const original = { width: innerWidth, height: innerHeight };
        const descriptor = Object.getOwnPropertyDescriptor(window, 'innerHeight');
        const root = document.documentElement;
        const resize = async (layout: number, visible: number) => {
            Object.defineProperty(window, 'innerHeight', { configurable: true, value: layout });
            Object.defineProperty(viewport, 'height', { configurable: true, value: visible });
            viewport.dispatchEvent(new Event('resize'));
            await nextFrame();
        };
        try {
            await setViewport({ width: 402, height: 874 });
            for (const height of [874, 471]) {
                await resize(height, 471);
                expect(root.dataset.keyboardVisual).to.equal('1');
                expect(root.style.getPropertyValue('--app-vh')).to.equal('471px');
                await resize(874, 874);
                expect(root.hasAttribute('data-keyboard-visual')).to.equal(false);
            }
        } finally {
            if (descriptor) Object.defineProperty(window, 'innerHeight', descriptor);
            else Reflect.deleteProperty(window, 'innerHeight');
            Reflect.deleteProperty(viewport, 'height');
            await setViewport(original);
            viewport.dispatchEvent(new Event('resize'));
            await nextFrame();
        }
    });
});
