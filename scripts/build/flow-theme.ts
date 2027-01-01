/** Project the platform CSS variables used by Flow UI into an isolated shadow host.
 * The widget must work on a third-party page with no platform stylesheet.
 */
import { readFileSync } from 'node:fs';
import path from 'node:path';

// Shared Lit controls consume these tokens directly inside the widget's shadow tree.
// Resolve them from the same palette as Flow UI, even on a page without tokens.css.
const controlTokens = new Set([
    '--dense-action-size', '--inline-action-size', '--inline-action-target', '--toolbar-action-height', '--toolbar-action-gap',
    '--control-min-tap-target', '--control-border', '--switch-thumb', '--badge-min-height', '--badge-overlay-size',
    '--accent', '--accent-subtle', '--text-on-accent', '--text-secondary', '--text-tertiary',
    '--border-subtle', '--glass-solid-subtle', '--glass-solid-medium', '--glass-shadow-subtle',
    '--glass-border-medium', '--platform-btn-edge', '--platform-btn-edge-pressed',
    '--error', '--error-bg', '--warning', '--focus-outline', '--opacity-disabled',
    '--text-xs', '--text-sm', '--font-medium', '--font-semibold', '--leading-normal',
    '--motion-duration-micro', '--motion-ease-standard', '--motion-transition-colors',
]);

function declarations(source: string, selector: string): Map<string, string> {
    const result = new Map<string, string>();
    const blocks = source.replace(/\/\*[\s\S]*?\*\//g, '').replace(/@import[^;]+;/g, '').split('}');
    for (const block of blocks) {
        const start = block.lastIndexOf('{');
        if (start < 0 || !block.slice(0, start).trim().split(/,\s*/).includes(selector)) continue;
        for (const match of block.slice(start + 1).matchAll(/(--[\w-]+)\s*:\s*([^;]+);/g)) {
            if (match[1] && match[2]) result.set(match[1], match[2].trim());
        }
    }
    if (!result.size) throw new Error(`Missing UI token declarations for ${selector}`);
    return result;
}

export function flowTheme(root: string): { css: string; watchFiles: string[] } {
    const platform = path.join(root, 'core/frontend/static/assets/css/tokens.css');
    const flow = path.join(root, 'core/frontend/static/lib/flow-ui/shell/tokens.css');
    const shared = readFileSync(platform, 'utf8');
    const shell = readFileSync(flow, 'utf8');
    const values = new Map([...declarations(shared, ':root'), ...declarations(shell, ':root')]);

    function project(tokens = values): Map<string, string> {
        const output = new Map<string, string>();
        function resolve(name: string, trail: string[] = []): string {
            if (trail.includes(name)) throw new Error(`Cyclic Flow UI dependency ${[...trail, name].join(' → ')}`);
            const value = tokens.get(name);
            if (!value) throw new Error(`Unknown Flow UI dependency ${name}`);
            return value.replace(/var\(\s*(--[\w-]+)\s*\)/g, (match, key: string) => {
                const resolved = resolve(key, [...trail, name]);
                return key.startsWith('--flow-ui-') ? match : resolved;
            });
        }
        for (const name of tokens.keys()) {
            if (name === '--font-sans' || name === '--font-mono') {
                output.set(name, `var(--flow-ui-embed-${name.slice('--font-'.length)}, ${resolve(name)})`);
            } else if (name.startsWith('--flow-ui-') || name === '--font-feature-sans' || name === '--tracking-normal') {
                output.set(name, resolve(name));
            }
        }
        for (const name of tokens.keys()) {
            if (controlTokens.has(name) || /^--(?:space-\d+|radius-[\w-]+|control-(?:height|radius)(?:-[\w-]+)?)$/.test(name)) {
                output.set(name, resolve(name));
            }
        }
        return output;
    }

    const serialize = (entries: Map<string, string>) =>
        Array.from(entries, ([key, value]) => `${key}:${value};`).join('');
    const dark = project();
    // Token files use flat @media blocks with a single :root declaration.
    // Re-resolve aliases and emit only the widget properties affected by each query.
    const responsive: string[] = [];
    for (const source of [shared, shell]) {
        const css = source.replace(/\/\*[\s\S]*?\*\//g, '');
        for (const match of css.matchAll(/@media\s+([^{}]+?)\s*\{\s*(:root\s*\{[^{}]+\})\s*\}/g)) {
            const overrides = declarations(match[2]!, ':root');
            const variant = project(new Map([...values, ...overrides]));
            for (const [key, value] of dark) {
                if (variant.get(key) === value) variant.delete(key);
            }
            if (variant.size) responsive.push(`@media ${match[1]}{:host{${serialize(variant)}}}`);
        }
    }
    for (const [name, value] of declarations(shared, '[data-theme="light"]')) values.set(name, value);
    for (const [name, value] of declarations(shell, "html[data-theme='light']")) values.set(name, value);
    const light = project();
    for (const [key, value] of dark) {
        if (light.get(key) === value) light.delete(key);
    }
    return {
        css: `:host{${serialize(dark)}}:host([data-resolved-theme="light"]){${serialize(light)}}${responsive.join('')}`,
        watchFiles: [platform, flow],
    };
}
