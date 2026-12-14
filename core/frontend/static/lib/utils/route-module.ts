import { html, type TemplateResult } from 'lit';
import { until } from 'lit/directives/until.js';

/** Retain route parameters on the caller. Only the module load is shared. */
export function routeModule(load: () => Promise<unknown>) {
    let ready = false;
    let pending: Promise<void> | undefined;
    return (page: TemplateResult): TemplateResult => {
        if (ready) return page;
        pending ??= load().then(() => { ready = true; });
        const content = pending.then(() => page, (error: unknown) => {
            pending = undefined;
            window.reportError(error);
            return html`<platform-shell-page kind="server-error"></platform-shell-page>`;
        });
        return html`${until(content, html`<platform-empty-state class="loading-container" loading></platform-empty-state>`)}`;
    };
}
