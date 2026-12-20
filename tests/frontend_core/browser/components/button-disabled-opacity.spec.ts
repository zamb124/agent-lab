/**
 * Кнопки: общая непрозрачность отключённых команд и видимый индикатор загрузки,
 * классические .btn и .btn-icon, плотности и запрещённые атрибуты.
 */

import { html as litHtml, css } from 'lit';
import type { CSSResultGroup, TemplateResult } from 'lit';
import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';

const SHOT = '/tmp/button-disabled-opacity.png';
const LABEL_STYLE = 'margin:0;font-size:var(--text-xs);font-weight:var(--font-semibold);letter-spacing:var(--tracking-wide);color:var(--text-tertiary);text-transform:uppercase;';

class ButtonStyleHost extends PlatformElement {
    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: flex;
                flex-wrap: wrap;
                align-items: center;
                gap: var(--space-3);
            }
        `,
    ];

    override render(): TemplateResult {
        return litHtml`
            <button type="button" class="btn btn-primary" data-kind="classic-save">Готово</button>
            <button type="button" class="btn btn-secondary" data-kind="classic-archive" disabled>Архив</button>
            <button type="button" class="btn-icon" data-kind="classic-icon" disabled aria-label="Ещё"><platform-icon name="settings"></platform-icon></button>
            <button type="button" class="btn-icon sm" data-kind="classic-sm" disabled aria-label="Мелко"><platform-icon name="search"></platform-icon></button>
            <button type="button" class="btn-icon lg" data-kind="classic-lg" aria-label="Крупно"><platform-icon name="layers"></platform-icon></button>
            <a class="btn btn-primary" data-kind="classic-link" href="#button-stay">Ссылка</a>
        `;
    }
}

if (customElements.get('frontend-core-button-style-host') === undefined) {
    customElements.define('frontend-core-button-style-host', ButtonStyleHost);
}

type Action = HTMLElement & {
    disabled: boolean;
    loading: boolean;
    updateComplete: Promise<boolean>;
};

function isAction(el: Element): el is Action {
    return el instanceof HTMLElement
        && el.shadowRoot !== null
        && 'disabled' in el
        && typeof el.disabled === 'boolean'
        && 'loading' in el
        && typeof el.loading === 'boolean'
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function action(name: string): Action {
    const el = document.querySelector(`platform-button[data-name="${name}"]`);
    if (el === null || !isAction(el)) throw new Error(`button ${name} required`);
    return el;
}

function face(el: Action): HTMLButtonElement {
    const button = shadow(el).querySelector('button');
    if (!(button instanceof HTMLButtonElement)) throw new Error('inner button required');
    return button;
}

function classic(kind: string): HTMLElement {
    const host = document.querySelector('frontend-core-button-style-host');
    if (!(host instanceof HTMLElement) || host.shadowRoot === null) throw new Error('classic host required');
    const node = host.shadowRoot.querySelector(`[data-kind="${kind}"]`);
    if (!(node instanceof HTMLElement)) throw new Error(`classic ${kind} required`);
    return node;
}

function buttonText(event: Event): string {
    for (const node of event.composedPath()) {
        if (!(node instanceof HTMLElement)) continue;
        const label = node.getAttribute('aria-label');
        if (label !== null && label.length > 0) return label;
        if (node instanceof HTMLButtonElement || node.tagName === 'PLATFORM-BUTTON') {
            const text = node.textContent;
            if (text !== null && text.trim().length > 0) return text.trim();
        }
    }
    throw new Error('button label required');
}

describe('platform button disabled opacity', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        await setViewport({ width: 1000, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('выключенная кнопка берёт общую непрозрачность и не срабатывает', async () => {
        const clicks: string[] = [];
        await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
                <platform-island data-shot="actions" style="display:block;width:520px;">
                    <div style="display:flex;flex-direction:column;gap:var(--space-4);">
                        <p style=${LABEL_STYLE}>Действия</p>
                        <div style="display:flex;flex-wrap:wrap;align-items:center;gap:var(--space-3);">
                            <platform-button data-name="create" variant="primary" @click=${(event: Event) => clicks.push(buttonText(event))}>Создать</platform-button>
                            <platform-button data-name="draft" variant="secondary" disabled @click=${() => { throw new Error('disabled button emitted click'); }}>Черновик</platform-button>
                            <platform-button data-name="remove" variant="danger" disabled @click=${() => { throw new Error('danger button emitted click'); }}>Удалить</platform-button>
                            <platform-button data-name="saving" variant="primary" loading @click=${() => { throw new Error('loading button emitted click'); }}>Сохранение</platform-button>
                        </div>
                        <div style="display:flex;align-items:center;gap:var(--space-3);">
                            <platform-button data-name="add" icon-only variant="secondary" aria-label="Добавить" @click=${(event: Event) => clicks.push(buttonText(event))}>
                                <platform-icon name="plus"></platform-icon>
                            </platform-button>
                            <platform-button data-name="trash" icon-only variant="ghost" danger aria-label="Удалить" disabled @click=${() => { throw new Error('icon button emitted click'); }}>
                                <platform-icon name="trash"></platform-icon>
                            </platform-button>
                            <platform-button data-name="compact" density="compact" variant="accent" disabled>Коротко</platform-button>
                            <platform-button data-name="dense" density="dense" variant="ghost" disabled>Плотно</platform-button>
                        </div>
                        <p style=${LABEL_STYLE}>Форма</p>
                        <frontend-core-button-style-host @click=${(event: Event) => clicks.push(buttonText(event))}></frontend-core-button-style-host>
                    </div>
                </platform-island>
                <div style="position:absolute;left:-999px;top:0;">
                    <platform-button data-name="empty"></platform-button>
                    <platform-button data-name="submit" type="submit">Отправить</platform-button>
                    <platform-button data-name="block" block variant="secondary" disabled>На всю ширину</platform-button>
                </div>
            </div>
        `);

        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('button opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        const create = action('create');
        await elementUpdated(create);
        await waitUntil(
            () => getComputedStyle(face(action('draft'))).opacity === mutedOpacity
                && getComputedStyle(classic('classic-archive')).opacity === mutedOpacity,
            'buttons faded',
            { timeout: 1000 },
        );

        const spinner = shadow(action('saving')).querySelector('platform-spinner');
        if (!(spinner instanceof HTMLElement)) throw new Error('saving spinner required');
        await Promise.all(spinner.getAnimations().map(animation => animation.finished));
        expect(getComputedStyle(spinner).opacity).to.equal('1');

        const island = document.querySelector('platform-island[data-shot="actions"]');
        if (!(island instanceof HTMLElement) || island.shadowRoot === null) throw new Error('button island required');
        const content = island.shadowRoot.querySelector('.island-content');
        if (!(content instanceof HTMLElement)) throw new Error('island content required');
        expect(getComputedStyle(content).paddingTop).to.equal('24px');
        expect(getComputedStyle(content).paddingLeft).to.equal('24px');
        const box = island.getBoundingClientRect();
        if (box.width < 280 || box.height < 120 || box.top < 0 || box.bottom > window.innerHeight) {
            throw new Error(`button clip ${box.x},${box.y} ${box.width}x${box.height}`);
        }
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });

        const draft = face(action('draft'));
        const remove = face(action('remove'));
        const saving = face(action('saving'));
        const createFace = face(create);
        expect(createFace.disabled).to.equal(false);
        expect(getComputedStyle(createFace).opacity).to.equal('1');
        expect(createFace.classList.contains('primary')).to.equal(true);
        expect(draft.disabled).to.equal(true);
        expect(draft.classList.contains('secondary')).to.equal(true);
        expect(getComputedStyle(draft).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(draft).cursor).to.equal('not-allowed');
        expect(remove.classList.contains('danger')).to.equal(true);
        expect(getComputedStyle(remove).opacity).to.equal(mutedOpacity);
        expect(saving.disabled).to.equal(true);
        expect(saving.getAttribute('aria-busy')).to.equal('true');
        expect(getComputedStyle(saving).opacity).to.equal('1');
        expect(getComputedStyle(saving).cursor).to.equal('progress');
        const savingLabel = action('saving').textContent;
        if (savingLabel === null) throw new Error('saving label required');
        expect(savingLabel.trim()).to.equal('Сохранение');

        const add = face(action('add'));
        const trash = face(action('trash'));
        expect(add.getAttribute('aria-label')).to.equal('Добавить');
        expect(add.disabled).to.equal(false);
        expect(getComputedStyle(add).width).to.equal('36px');
        expect(trash.disabled).to.equal(true);
        expect(trash.classList.contains('ghost-danger')).to.equal(true);
        expect(getComputedStyle(trash).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(face(action('compact'))).opacity).to.equal(mutedOpacity);
        expect(action('compact').getAttribute('density')).to.equal('compact');
        expect(getComputedStyle(face(action('dense'))).opacity).to.equal(mutedOpacity);
        expect(action('dense').getAttribute('density')).to.equal('dense');

        const emptyFace = face(action('empty'));
        const emptyText = emptyFace.textContent;
        if (emptyText === null) throw new Error('empty button text required');
        expect(emptyText.trim()).to.equal('');
        expect(emptyFace.hasAttribute('aria-label')).to.equal(false);
        expect(face(action('submit')).getAttribute('type')).to.equal('submit');
        expect(action('block').hasAttribute('block')).to.equal(true);
        expect(getComputedStyle(face(action('block'))).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(face(action('block'))).width).to.not.equal('0px');

        const archive = classic('classic-archive');
        const save = classic('classic-save');
        const icon = classic('classic-icon');
        const small = classic('classic-sm');
        const large = classic('classic-lg');
        const link = classic('classic-link');
        if (!(archive instanceof HTMLButtonElement) || !(save instanceof HTMLButtonElement)) {
            throw new Error('classic buttons required');
        }
        if (!(icon instanceof HTMLButtonElement) || !(small instanceof HTMLButtonElement) || !(large instanceof HTMLButtonElement)) {
            throw new Error('classic icons required');
        }
        expect(getComputedStyle(save).opacity).to.equal('1');
        expect(archive.disabled).to.equal(true);
        expect(getComputedStyle(archive).opacity).to.equal(mutedOpacity);
        // Keep the native disabled button under the pointer so the click cannot pass through.
        expect(getComputedStyle(archive).pointerEvents).to.equal('auto');
        expect(getComputedStyle(archive).cursor).to.equal('not-allowed');
        expect(getComputedStyle(icon).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(icon).cursor).to.equal('not-allowed');
        expect(getComputedStyle(small).width).to.equal('28px');
        expect(getComputedStyle(small).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(large).width).to.equal('44px');
        expect(getComputedStyle(large).opacity).to.equal('1');
        expect(link.tagName).to.equal('A');
        expect(getComputedStyle(link).opacity).to.equal('1');

        createFace.click();
        add.click();
        save.click();
        large.click();
        draft.click();
        remove.click();
        saving.click();
        archive.click();
        icon.click();
        expect(clicks).to.deep.equal(['Создать', 'Добавить', 'Готово', 'Крупно']);

        action('create').disabled = true;
        await elementUpdated(action('create'));
        await waitUntil(
            () => getComputedStyle(face(action('create'))).opacity === mutedOpacity,
            'create faded',
            { timeout: 1000 },
        );
        expect(face(action('create')).disabled).to.equal(true);
        face(action('create')).click();
        expect(clicks).to.deep.equal(['Создать', 'Добавить', 'Готово', 'Крупно']);
    });

    it('неизвестная плотность и старые атрибуты падают', async () => {
        const density = document.createElement('platform-button');
        density.setAttribute('density', 'weird');
        document.body.appendChild(density);
        let thrown: unknown = null;
        if (!('updateComplete' in density) || !(density.updateComplete instanceof Promise)) {
            density.remove();
            throw new Error('button update required');
        }
        try {
            await density.updateComplete;
        } catch (error) {
            thrown = error;
        }
        density.remove();
        if (!(thrown instanceof Error) || !thrown.message.includes('density')) {
            throw new Error('bad density must throw');
        }

        const sized = document.createElement('platform-button');
        if (!('attributeChangedCallback' in sized) || typeof sized.attributeChangedCallback !== 'function') {
            throw new Error('button attribute callback required');
        }
        const rejectSize = sized.attributeChangedCallback.bind(sized);
        let sizeThrown: unknown = null;
        try {
            rejectSize('size', null, 'lg');
        } catch (error) {
            sizeThrown = error;
        }
        if (!(sizeThrown instanceof Error) || !sizeThrown.message.includes('density')) {
            throw new Error('size attribute must throw');
        }

        const busy = document.createElement('platform-button');
        if (!('attributeChangedCallback' in busy) || typeof busy.attributeChangedCallback !== 'function') {
            throw new Error('button attribute callback required');
        }
        const rejectBusy = busy.attributeChangedCallback.bind(busy);
        let busyThrown: unknown = null;
        try {
            rejectBusy('busy', null, '');
        } catch (error) {
            busyThrown = error;
        }
        if (!(busyThrown instanceof Error) || !busyThrown.message.includes('loading')) {
            throw new Error('busy attribute must throw');
        }
    });
});
