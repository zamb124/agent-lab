/** Рендер activityChips в HTML-строку для чистых assertion без холста приложения. */

import { render } from 'lit';
import { activityChips } from '@platform/lib/flow-ui/blocks/platform.js';

export async function renderActivityChips(
    items: ReadonlyArray<{ id: unknown; kind: string; status: string; label: string; detail: string }>,
    locale: string,
): Promise<string> {
    const host = document.createElement('div');
    document.body.appendChild(host);
    try {
        render(activityChips(items as never, locale), host);
        await new Promise((resolve) => setTimeout(resolve, 0));
        return host.innerHTML;
    } finally {
        host.remove();
    }
}
