/**
 * Палитра: выключенные свотч и сброс на общей непрозрачности,
 * ключ, свой hex, пустое и неизвестное значение.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import { COLOR_PALETTE } from '@platform/lib/utils/color-palette.js';
import platformRu from '../../../../core/i18n/translations/ru/platform.json' with { type: 'json' };
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/platform-palette-color-picker.js';

const SHOT = '/tmp/palette-color-opacity.png';
const LABEL_STYLE = 'margin:0;font-size:var(--text-xs);font-weight:var(--font-semibold);letter-spacing:var(--tracking-wide);color:var(--text-tertiary);text-transform:uppercase;';

type Picker = HTMLElement & {
    value: string;
    disabled: boolean;
    allowClear: boolean;
    updateComplete: Promise<boolean>;
};

function seedPlatform(): void {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.ru;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'ru', bundle: { ...previous, platform: platformRu } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'ru', default_namespace: 'platform' },
        { source: 'system' },
    );
}

function readValue(event: Event): string {
    if (!(event instanceof CustomEvent)) throw new Error('palette event required');
    const detail: unknown = event.detail;
    if (typeof detail !== 'object' || detail === null) throw new Error('palette value required');
    if (!('value' in detail)) throw new Error('palette value required');
    const value = detail.value;
    if (typeof value !== 'string') throw new Error('palette value required');
    return value;
}

function isPicker(el: Element): el is Picker {
    return el instanceof HTMLElement
        && el.shadowRoot !== null
        && 'value' in el
        && typeof el.value === 'string'
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function picker(name: string): Picker {
    const el = document.querySelector(`platform-palette-color-picker[data-name="${name}"]`);
    if (el === null || !isPicker(el)) throw new Error(`palette ${name} required`);
    return el;
}

function swatches(el: Picker): HTMLButtonElement[] {
    return [...shadow(el).querySelectorAll('button.swatch')].filter(
        (node): node is HTMLButtonElement => node instanceof HTMLButtonElement,
    );
}

function byLabel(el: Picker, label: string): HTMLButtonElement {
    const found = swatches(el).find((button) => button.getAttribute('aria-label') === label);
    if (found === undefined) throw new Error(`swatch ${label} required`);
    return found;
}

function clearButton(el: Picker): HTMLButtonElement {
    const button = shadow(el).querySelector('button.clear');
    if (!(button instanceof HTMLButtonElement)) throw new Error('palette clear required');
    return button;
}

function clearLabel(el: Picker): string {
    const text = clearButton(el).textContent;
    if (text === null) throw new Error('palette clear label required');
    return text.trim();
}

describe('platform palette disabled opacity', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('platform');
        bootstrapTestBus();
        seedPlatform();
        await ensureTokensLoaded();
        await setViewport({ width: 980, height: 860 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('выключенные свотч и сброс берут общую непрозрачность', async () => {
        const changes: string[] = [];
        const inputs: string[] = [];
        const remember = (bucket: string[]) => (event: Event) => {
            bucket.push(readValue(event));
        };
        await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
                <platform-island data-shot="palette" style="display:block;width:640px;">
                    <div style="display:flex;flex-direction:column;gap:var(--space-5);">
                        <div style="display:flex;flex-direction:column;gap:var(--space-2);">
                            <p style=${LABEL_STYLE}>Тип</p>
                            <platform-palette-color-picker
                                data-name="type"
                                allow-clear
                                value="mint"
                                @change=${remember(changes)}
                                @input=${remember(inputs)}
                            ></platform-palette-color-picker>
                        </div>
                        <div style="display:flex;flex-direction:column;gap:var(--space-2);">
                            <p style=${LABEL_STYLE}>Свой</p>
                            <platform-palette-color-picker
                                data-name="custom"
                                allow-clear
                                value="#b794f6"
                                @change=${remember(changes)}
                                @input=${remember(inputs)}
                            ></platform-palette-color-picker>
                        </div>
                        <div style="display:flex;flex-direction:column;gap:var(--space-2);">
                            <p style=${LABEL_STYLE}>Архив</p>
                            <platform-palette-color-picker
                                data-name="locked"
                                allow-clear
                                disabled
                                value="rose"
                                @change=${() => { throw new Error('disabled palette emitted change'); }}
                                @input=${() => { throw new Error('disabled palette emitted input'); }}
                            ></platform-palette-color-picker>
                        </div>
                    </div>
                </platform-island>
                <div style="position:absolute;left:-999px;top:0;width:640px;">
                    <platform-palette-color-picker data-name="empty" allow-clear></platform-palette-color-picker>
                    <platform-palette-color-picker
                        data-name="unknown"
                        allow-clear
                        value="banana"
                        @change=${remember(changes)}
                    ></platform-palette-color-picker>
                    <platform-palette-color-picker data-name="key" value="SKY"></platform-palette-color-picker>
                    <platform-palette-color-picker data-name="spaced" value="  mint  "></platform-palette-color-picker>
                    <platform-palette-color-picker data-name="short" value="#abc" allow-clear></platform-palette-color-picker>
                    <platform-palette-color-picker data-name="noclear" value="amber"></platform-palette-color-picker>
                </div>
            </div>
        `);

        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('palette opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        const typePicker = picker('type');
        await elementUpdated(typePicker);
        await waitUntil(
            () => {
                const text = clearLabel(typePicker);
                return text === 'Clear' || text === 'Сбросить' || text === 'palette_color_picker.clear';
            },
            'palette i18n',
            { timeout: 5000 },
        );
        seedPlatform();
        await waitUntil(
            () => clearLabel(typePicker) === 'Сбросить',
            'palette ru',
            { timeout: 3000 },
        );

        const island = document.querySelector('platform-island[data-shot="palette"]');
        if (!(island instanceof HTMLElement) || island.shadowRoot === null) throw new Error('palette island required');
        const content = island.shadowRoot.querySelector('.island-content');
        if (!(content instanceof HTMLElement)) throw new Error('island content required');
        expect(getComputedStyle(content).paddingTop).to.equal('24px');
        expect(getComputedStyle(content).paddingLeft).to.equal('24px');
        const box = island.getBoundingClientRect();
        if (box.width < 320 || box.height < 120 || box.top < 0 || box.bottom > window.innerHeight) {
            throw new Error(`palette clip ${box.x},${box.y} ${box.width}x${box.height}`);
        }
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });

        const mint = COLOR_PALETTE.find((entry) => entry.key === 'mint');
        const rose = COLOR_PALETTE.find((entry) => entry.key === 'rose');
        const sky = COLOR_PALETTE.find((entry) => entry.key === 'sky');
        const amber = COLOR_PALETTE.find((entry) => entry.key === 'amber');
        const gray = COLOR_PALETTE.find((entry) => entry.key === 'gray');
        if (mint === undefined || rose === undefined || sky === undefined || amber === undefined || gray === undefined) {
            throw new Error('palette entries required');
        }

        expect(swatches(typePicker).length).to.equal(COLOR_PALETTE.length);
        const mintSwatch = byLabel(typePicker, `mint ${mint.dot}`);
        expect(mintSwatch.classList.contains('active')).to.equal(true);
        expect(mintSwatch.disabled).to.equal(false);
        expect(getComputedStyle(mintSwatch).opacity).to.equal('1');
        expect(getComputedStyle(mintSwatch).width).to.equal('22px');
        expect(getComputedStyle(mintSwatch).height).to.equal('22px');
        expect(getComputedStyle(mintSwatch).backgroundColor).to.equal('rgb(52, 195, 143)');
        const idle = byLabel(typePicker, `gray ${gray.dot}`);
        expect(getComputedStyle(mintSwatch).boxShadow).to.not.equal(getComputedStyle(idle).boxShadow);
        const typeClear = clearButton(typePicker);
        expect(typeClear.disabled).to.equal(false);
        expect(getComputedStyle(typeClear).opacity).to.equal('1');
        expect(typePicker.value).to.equal('mint');

        const custom = picker('custom');
        expect(swatches(custom).length).to.equal(COLOR_PALETTE.length + 1);
        const customSwatch = byLabel(custom, '#b794f6');
        expect(customSwatch.classList.contains('active')).to.equal(true);
        expect(getComputedStyle(customSwatch).backgroundColor).to.equal('rgb(183, 148, 246)');
        expect(swatches(custom).filter((button) => button.classList.contains('active')).length).to.equal(1);

        const locked = picker('locked');
        const roseSwatch = byLabel(locked, `rose ${rose.dot}`);
        const lockedClear = clearButton(locked);
        expect(locked.disabled).to.equal(true);
        expect(roseSwatch.classList.contains('active')).to.equal(true);
        expect(roseSwatch.disabled).to.equal(true);
        expect(lockedClear.disabled).to.equal(true);
        expect(getComputedStyle(roseSwatch).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(roseSwatch).boxShadow).to.equal(getComputedStyle(mintSwatch).boxShadow);
        expect(getComputedStyle(lockedClear).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(byLabel(locked, `mint ${mint.dot}`)).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(roseSwatch).cursor).to.equal('not-allowed');
        expect(getComputedStyle(lockedClear).cursor).to.equal('not-allowed');
        for (const button of swatches(locked)) {
            expect(button.disabled).to.equal(true);
            expect(getComputedStyle(button).opacity).to.equal(mutedOpacity);
        }

        roseSwatch.click();
        lockedClear.click();
        byLabel(locked, `sky ${sky.dot}`).click();
        expect(locked.value).to.equal('rose');
        expect(changes).to.deep.equal([]);

        byLabel(typePicker, `sky ${sky.dot}`).click();
        await elementUpdated(typePicker);
        expect(changes).to.deep.equal([sky.dot]);
        expect(inputs).to.deep.equal([sky.dot]);
        expect(typePicker.value).to.equal('mint');

        typeClear.click();
        expect(changes).to.deep.equal([sky.dot, '']);
        expect(inputs).to.deep.equal([sky.dot, '']);

        const empty = picker('empty');
        expect(shadow(empty).querySelector('button.clear')).to.equal(null);
        expect(swatches(empty).some((button) => button.classList.contains('active'))).to.equal(false);

        const unknown = picker('unknown');
        expect(clearLabel(unknown)).to.equal('Сбросить');
        expect(swatches(unknown).length).to.equal(COLOR_PALETTE.length);
        expect(swatches(unknown).some((button) => button.classList.contains('active'))).to.equal(false);
        byLabel(unknown, `amber ${amber.dot}`).click();
        expect(changes[changes.length - 1]).to.equal(amber.dot);

        const key = picker('key');
        expect(byLabel(key, `sky ${sky.dot}`).classList.contains('active')).to.equal(true);
        expect(shadow(key).querySelector('button.clear')).to.equal(null);

        const spaced = picker('spaced');
        expect(byLabel(spaced, `mint ${mint.dot}`).classList.contains('active')).to.equal(true);

        const short = picker('short');
        expect(clearButton(short)).to.exist;
        expect(swatches(short).some((button) => button.classList.contains('active'))).to.equal(false);
        expect(swatches(short).length).to.equal(COLOR_PALETTE.length);

        const noclear = picker('noclear');
        expect(shadow(noclear).querySelector('button.clear')).to.equal(null);
        expect(byLabel(noclear, `amber ${amber.dot}`).classList.contains('active')).to.equal(true);

        customSwatch.click();
        expect(changes[changes.length - 1]).to.equal(amber.dot);
    });
});
