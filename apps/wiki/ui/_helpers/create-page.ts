import type { PlatformElement } from '@platform/lib/platform-element/index.js';

/** Все точки создания открывают подтверждённую страницу. Дерево получает wiki/page/created. */
export function useWikiPageCreation(host: PlatformElement) {
    const operation = host.useOp('wiki/page_create');
    return {
        operation,
        async open(parentPageId: string | null = null) {
            if (operation.busy) return;
            const response = await operation.run({ title: '', parent_page_id: parentPageId });
            if (response !== null) host.navigate('wiki_page', { pageId: response.page.wiki_page_id });
        },
    };
}
