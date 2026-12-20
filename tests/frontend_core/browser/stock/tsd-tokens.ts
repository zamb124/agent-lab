import { tsdTokens } from '../../../../apps/stock/ui/pages/tsd/tsd-tokens.js';

/** Изолированный экран наследует тот же масштаб и палитру, что и в оболочке ТСД. */
export function mountTsdTokens(): void {
    const style = document.createElement('style');
    style.id = 'tsd-test-tokens';
    style.textContent = tsdTokens.cssText.replace(':host', ':root');
    document.head.appendChild(style);
}

export function unmountTsdTokens(): void {
    document.getElementById('tsd-test-tokens')?.remove();
}
