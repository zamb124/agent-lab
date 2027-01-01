/// <reference types="node" />
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

import { flowTheme } from '../../../../scripts/build/flow-theme.js';
import { resolveFlowUITheme } from '../../../../core/frontend/static/lib/flow-ui/shell/resolve-theme.js';

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../..');
const HOST_SOURCE = readFileSync(
    path.join(REPO_ROOT, 'core/frontend/static/lib/flow-ui/components/platform-flow-ui.ts'),
    'utf8',
);
const HOST_STYLES = flowTheme(REPO_ROOT).css;

describe('embed theme isolation', () => {
    it('projects toolbar heights for desktop, narrow and touch layouts', () => {
        expect(HOST_STYLES).toContain('--flow-ui-action-height:36px;');
        expect(HOST_STYLES).toContain('@media (max-width: 767px){:host{--flow-ui-action-height:44px;');
        expect(HOST_STYLES).toContain('@media (pointer: coarse), (hover: none){:host{--flow-ui-action-height:48px;');
        expect(HOST_STYLES).toContain('--flow-ui-action-height:var(--flow-ui-tap);');
    });

    it('supplies shared controls without relying on the embedding page', () => {
        expect(HOST_STYLES).toContain('--radius-full:9999px;');
        expect(HOST_STYLES).toContain('--inline-action-size:24px;');
        expect(HOST_STYLES).toContain('--dense-action-size:32px;');
        expect(HOST_STYLES).toContain('--dense-action-size:48px;');
        expect(HOST_STYLES).toContain('--toolbar-action-gap:0.25rem;');
        expect(HOST_STYLES).toContain('--flow-ui-space-1:0.25rem;');
    });

    it('resolves auto to dark when the host page has no data-theme', () => {
        const doc = {
            documentElement: {
                getAttribute() {
                    return null;
                },
            },
        };
        expect(Reflect.apply(resolveFlowUITheme, null, ['auto', doc])).toBe('dark');
    });

    it('paints dark and light palettes on the widget, not host --text-primary', () => {
        expect(HOST_SOURCE).toContain("this.setAttribute('data-resolved-theme', resolveFlowUITheme(this.theme, globalThis.document))");
        const [darkBlock, lightBlock] = HOST_STYLES.split(':host([data-resolved-theme="light"])');
        expect(darkBlock).toContain('--flow-ui-text:#F5F6FC;');
        expect(lightBlock).toContain('--flow-ui-text:#191B21;');
        expect(HOST_STYLES).not.toMatch(/var\(--(?!flow-ui-)/);
        expect(HOST_STYLES).not.toContain('--text-primary:');
    });
});
