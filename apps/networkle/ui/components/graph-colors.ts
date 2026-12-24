import { cssVar } from '@platform/lib/utils/css-var.js';
import { resolvePaletteColor } from '@platform/lib/utils/color-palette.js';

// WebGL and canvas need concrete colors. Resolve at draw time to follow the active theme.
export const graphColors = {
    get node() { return cssVar('--accent-tertiary', resolvePaletteColor('violet')); },
    get selected() { return cssVar('--accent', resolvePaletteColor('default')); },
    get title() { return cssVar('--text-primary', 'black'); },
    get subtitle() { return cssVar('--text-secondary', 'dimgray'); },
    get muted() { return cssVar('--text-tertiary', resolvePaletteColor('gray')); },
    get directed() { return cssVar('--success', resolvePaletteColor('mint')); },
    get undirected() { return cssVar('--warning', resolvePaletteColor('amber')); },
    get highlighted() { return cssVar('--error', resolvePaletteColor('rose')); },
};
