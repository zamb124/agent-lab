import { platformStorageKey } from './storage-keys.js';
import { storageGet } from './platform-storage.js';
import type { ThemeState } from '../events/reducers/theme.js';

export const THEME_STORAGE_KEY = platformStorageKey('core', 'theme');

// До загрузки tokens.css браузеру уже нужен непрозрачный --bg-primary.
const CHROME_COLOR = { dark: '#141519', light: '#F6F7F9' };

export function initialPlatformTheme(): ThemeState {
    try {
        const mode = storageGet(THEME_STORAGE_KEY);
        if (mode === 'light' || mode === 'dark') return { mode, source: 'storage' };
    } catch (error) {
        // В изолированном webview localStorage может быть запрещён до старта SPA.
        if (!(error instanceof DOMException && error.name === 'SecurityError')) throw error;
    }
    return { mode: 'dark', source: 'system' };
}

export function syncPlatformThemeDom(mode: string): void {
    if (mode !== 'dark' && mode !== 'light') {
        throw new Error('syncPlatformThemeDom: mode must be dark or light');
    }
    if (typeof document === 'undefined') return;
    const root = document.documentElement;
    const lock = root.getAttribute('data-platform-theme-lock');
    const applied = lock === 'dark' || lock === 'light' ? lock : mode;
    root.setAttribute('data-theme', applied);
    root.style.colorScheme = applied;
    root.style.backgroundColor = CHROME_COLOR[applied];
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', CHROME_COLOR[applied]);
    document.querySelector('meta[name="color-scheme"]')?.setAttribute('content', applied);
}
