import { fixture, html, expect, elementUpdated } from '../../../../frontend_core/browser/helpers/render.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../../../../frontend_core/browser/helpers/dom.js';
import { emulateMedia } from '@web/test-runner-commands';
import '@platform/lib/components/platform-spinner.js';

it('reports one status and keeps a static indicator with reduced motion', async () => {
    await ensureTokensLoaded();
    await emulateMedia({ reducedMotion:'reduce' });
    try {
        const host = await fixture<TestEl>(html`<platform-spinner text="Загрузка" size="xs"></platform-spinner>`);
        const root = shadow(host);
        const image = qs(root, 'img');
        expect(getComputedStyle(image).animationName).to.equal('none');
        expect(image.clientWidth).to.equal(32);
        expect(qs(root, '[role=status]').textContent).to.equal('Загрузка');
        host.text = '';
        host.size = '20';
        await elementUpdated(host);
        const compact = qs(root, '.spinner-mark');
        expect(compact.offsetWidth).to.equal(20);
        expect(getComputedStyle(compact).animationName).to.equal('none');
        expect(getComputedStyle(compact).borderTopColor).to.equal(getComputedStyle(host).color);
        expect(compact.getAttribute('aria-hidden')).to.equal('true');
        expect(root.querySelector('[role=status]')).to.equal(null);
        expect(image.getAttribute('aria-hidden')).to.equal('true');
    } finally {
        await emulateMedia({ reducedMotion:'no-preference' });
    }
});
