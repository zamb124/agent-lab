import type { PlatformElement } from '../platform-element/index.js';
import type { CmCompartmentLike, CmEditorViewLike, CmModule } from './variable-extensions.js';

type ThemeModule = Pick<CmModule, 'Compartment' | 'oneDark' | 'syntaxHighlighting' | 'defaultHighlightStyle'> & {
    EditorView: Pick<CmModule['EditorView'], 'theme'>;
};
type Mode = 'light' | 'dark';

function editorTheme(cm: ThemeModule, mode: Mode) {
    const dark = mode === 'dark';
    const surface = cm.EditorView.theme({
        '&, .cm-scroller': { backgroundColor: dark ? 'var(--bg-primary)' : 'var(--glass-solid-medium)', color: 'var(--text-primary)' },
        '.cm-content': { caretColor: 'var(--accent)' },
        '.cm-gutters': {
            color: 'var(--text-secondary)',
            backgroundColor: 'var(--island-panel-bg)',
            borderRight: '1px solid var(--island-border)',
        },
        '.cm-activeLine, .cm-activeLineGutter': { backgroundColor: 'var(--accent-subtle)' },
        '.cm-selectionBackground, &.cm-focused .cm-selectionBackground': {
            backgroundColor: 'color-mix(in srgb, var(--accent) 28%, transparent)',
        },
        '.cm-cursor': { borderLeftColor: 'var(--accent)' },
        '.cm-matchingBracket, .cm-nonmatchingBracket': {
            backgroundColor: 'var(--accent-subtle)',
            outline: '1px solid var(--accent)',
        },
    }, { dark });
    return [surface, dark && cm.oneDark
        ? cm.oneDark
        : cm.syntaxHighlighting(cm.defaultHighlightStyle, { fallback: true })];
}

/** Keep syntax highlighting in sync with the effective theme, including embedded theme locks. */
export class EditorThemeController {
    private readonly preference;
    private readonly view: () => Pick<CmEditorViewLike, 'dispatch'> | null;
    private readonly observer = new MutationObserver(() => this.hostUpdated());
    private active: { mode: Mode; cm: ThemeModule; compartment: CmCompartmentLike } | null = null;

    constructor(host: PlatformElement, view: () => Pick<CmEditorViewLike, 'dispatch'> | null) {
        this.view = view;
        this.preference = host.select(state => state.theme.mode);
        host.addController(this);
    }

    hostConnected() {
        this.observer.observe(document.documentElement, { attributeFilter: ['data-theme', 'data-platform-theme-lock'] });
    }

    hostDisconnected() {
        this.observer.disconnect();
        this.active = null;
    }

    private get mode(): Mode {
        const theme = document.documentElement.dataset.theme;
        return theme === 'light' || theme === 'dark' ? theme : this.preference.value;
    }

    extension(cm: ThemeModule) {
        const compartment = new cm.Compartment();
        const mode = this.mode;
        this.active = { mode, cm, compartment };
        return compartment.of(editorTheme(cm, mode));
    }

    hostUpdated() {
        const view = this.view();
        if (!view || !this.active) return;
        const mode = this.mode;
        if (this.active.mode === mode) return;
        const { cm, compartment } = this.active;
        this.active.mode = mode;
        view.dispatch({ effects: compartment.reconfigure(editorTheme(cm, mode)) });
    }
}
