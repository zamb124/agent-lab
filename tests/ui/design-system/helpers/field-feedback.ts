import { fixture, html, expect, elementUpdated } from '../../../frontend_core/browser/helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../../../frontend_core/browser/helpers/reset.js';
import { qs, shadow, type TestEl } from '../../../frontend_core/browser/helpers/dom.js';
import '@platform/lib/components/fields/platform-field.js';

/** Test the focused native target across all intermediate shadow roots. */
export async function checkFieldFeedback(type: string, path: string[], config: Record<string, unknown> = {}): Promise<TestEl> {
    resetPlatformState();
    bootstrapTestBus();
    const field = await fixture<TestEl>(html`
        <platform-field mode="edit" type=${type} label="Проверка" hint="Подсказка"
            .config=${config} error="Исправьте значение"></platform-field>
    `);
    const target = () => path.reduce((node, selector) => qs(shadow(node), selector), field);
    const control = target();
    expect(control.getAttribute('aria-label')).to.equal('Проверка');
    expect(control.getAttribute('aria-description')).to.equal('Исправьте значение');
    expect(control.getAttribute('aria-invalid')).to.equal('true');
    control.focus();
    field.error = '';
    await elementUpdated(field);
    expect(target()).to.equal(control);
    expect(control.matches(':focus')).to.be.true;
    expect(control.getAttribute('aria-invalid')).not.to.equal('true');
    expect(control.getAttribute('aria-description')).to.equal('Подсказка');
    field.hint = '';
    await elementUpdated(field);
    expect(control.hasAttribute('aria-description')).to.be.false;
    field.disabled = true;
    await elementUpdated(field);
    return target();
}
