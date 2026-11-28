/**
 * Подписи split-панелей markdown используют общий широкий трекинг.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { seedPlatformMarkdownEditorI18n } from '../helpers/seed-platform-i18n.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/platform-markdown-editor.js';

const SHOT = '/tmp/markdown-split-label-tracking.png';

describe('markdown split label tracking', function () {
    this.timeout(30_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        setDefaultI18nNamespace('platform');
        await seedPlatformMarkdownEditorI18n();
        await ensureTokensLoaded();
        await setViewport({ width: 1200, height: 720 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('подписи Editor и Preview стоят на общем трекинге', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="probe" style="display:none;font-size:var(--text-xs);letter-spacing:var(--tracking-wide);"></span>
                <platform-island style="display:block;width:960px;">
                    <platform-markdown-editor
                        style="display:block;height:420px;"
                        .value=${'# Борщ\n\nКрасный суп с мясом.'}
                    ></platform-markdown-editor>
                </platform-island>
            </div>
        `);
        const editor = stage.querySelector('platform-markdown-editor');
        if (!(editor instanceof HTMLElement)) throw new Error('markdown editor required');
        const markdown = editor as TestEl & {
            _setMode: (mode: string) => void;
            _editorView: unknown;
        };
        await waitUntil(() => markdown._editorView !== null, 'CodeMirror ready', { timeout: 15_000 });
        markdown._setMode('split');
        await elementUpdated(markdown);
        await waitUntil(() => {
            const labels = markdown.shadowRoot?.querySelectorAll('.split-pane-label') ?? [];
            const text = [...labels].map((label) => label.textContent ?? '').join(' ');
            return text.includes('Editor') && text.includes('Preview');
        }, 'split labels ready', { timeout: 4000 });

        const probe = document.querySelector('#probe');
        const label = markdown.shadowRoot?.querySelector('.split-pane-label');
        if (!(probe instanceof HTMLElement) || !(label instanceof HTMLElement)) {
            throw new Error('split label required');
        }
        expect(getComputedStyle(label).letterSpacing).to.equal(getComputedStyle(probe).letterSpacing);

        const island = stage.querySelector('platform-island');
        if (!(island instanceof HTMLElement)) throw new Error('markdown island required');
        const box = island.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });

    it('встроенная подпись стоит на общем трекинге', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="probe" style="display:none;font-size:var(--text-sm);letter-spacing:var(--tracking-wide);"></span>
                <platform-island style="display:block;width:720px;">
                    <platform-markdown-editor
                        variant="embed"
                        label="Инструкция"
                        style="display:block;height:280px;"
                        .value=${'Короткий текст.'}
                    ></platform-markdown-editor>
                </platform-island>
            </div>
        `);
        const editor = stage.querySelector('platform-markdown-editor');
        if (!(editor instanceof HTMLElement)) throw new Error('embed editor required');
        const markdown = editor as TestEl & { _editorView: unknown };
        await waitUntil(() => markdown._editorView !== null, 'embed CodeMirror ready', { timeout: 15_000 });
        await waitUntil(() => {
            const label = markdown.shadowRoot?.querySelector('.editor-label');
            return label instanceof HTMLElement && label.textContent === 'Инструкция';
        }, 'embed label ready', { timeout: 4000 });

        const probe = document.querySelector('#probe');
        const label = markdown.shadowRoot?.querySelector('.editor-label');
        if (!(probe instanceof HTMLElement) || !(label instanceof HTMLElement)) {
            throw new Error('embed label required');
        }
        expect(getComputedStyle(label).letterSpacing).to.equal(getComputedStyle(probe).letterSpacing);

        const island = stage.querySelector('platform-island');
        if (!(island instanceof HTMLElement)) throw new Error('embed island required');
        const box = island.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: '/tmp/markdown-embed-label-tracking.png',
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
