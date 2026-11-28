/**
 * Подпись выбора пространства использует общий широкий трекинг.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/platform-sidebar-namespace-select.js';
import { type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/namespace-select-tracking.png';

function loadTokens() {
    return new Promise<void>((resolve, reject) => {
        const existing = document.querySelector(`link[rel="stylesheet"][href="${TOKENS_HREF}"]`);
        if (existing) {
            resolve();
            return;
        }
        const link = document.createElement('link');
        link.rel = 'stylesheet';
        link.href = TOKENS_HREF;
        link.onload = () => resolve();
        link.onerror = () => reject(new Error(`tokens.css: ${TOKENS_HREF}`));
        document.head.appendChild(link);
    });
}

function seedLocale() {
    const bus = getPlatformBus();
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'frontend' },
        { source: 'system' },
    );
}

describe('namespace select tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('frontend');
        bootstrapTestBus();
        seedLocale();
        await loadTokens();
        await setViewport({ width: 720, height: 420 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('подпись пространства стоит на общем трекинге', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="track" style="display:none;font-size:var(--text-xs);letter-spacing:var(--tracking-wide);"></span>
                <platform-island style="display:block;width:320px;">
                    <platform-sidebar-namespace-select
                        label="Workspace"
                        value="knowledge"
                        edit-title="Edit workspace"
                        add-title="Add workspace"
                        show-edit
                        .config=${{
                            values: [
                                { value: 'knowledge', label: 'Knowledge' },
                                { value: 'ops', label: 'Operations' },
                            ],
                        }}
                    ></platform-sidebar-namespace-select>
                </platform-island>
            </div>
        `);
        seedLocale();
        await waitUntil(() => {
            const select = document.querySelector('platform-sidebar-namespace-select');
            if (!(select instanceof HTMLElement) || select.shadowRoot === null) return false;
            const label = select.shadowRoot.querySelector('.label');
            const field = select.shadowRoot.querySelector('platform-field');
            const enumField = field instanceof HTMLElement
                ? field.shadowRoot?.querySelector('platform-field-enum')
                : null;
            const input = enumField instanceof HTMLElement
                ? enumField.shadowRoot?.querySelector('input')
                : null;
            return label instanceof HTMLElement
                && label.textContent === 'Workspace'
                && input instanceof HTMLInputElement
                && input.value === 'Knowledge';
        }, 'namespace select ready', { timeout: 4000 });

        const track = document.querySelector('#track');
        const select = document.querySelector('platform-sidebar-namespace-select');
        const label = select instanceof HTMLElement ? select.shadowRoot?.querySelector('.label') : null;
        if (!(track instanceof HTMLElement) || !(label instanceof HTMLElement)) {
            throw new Error('namespace label required');
        }
        expect(getComputedStyle(label).letterSpacing).to.equal(getComputedStyle(track).letterSpacing);

        const island = stage.querySelector('platform-island');
        if (!(island instanceof HTMLElement)) throw new Error('namespace island required');
        const box = island.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
