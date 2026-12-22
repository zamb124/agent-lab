/**
 * Состояние «пользователь в компании выбрал пространство NetWorkle».
 *
 * Все namespace-страницы NETWORKLE (entities, graph, suggests, tasks) рендерят
 * содержимое только при выбранном пространстве; без этого хелпера browser-спеки
 * видят лишь пустое состояние «Select a specific namespace». Хелпер проходит
 * канонический путь: auth user в bus + публичный setPlatformNamespaceSelection,
 * который обрабатывает настоящий ui.effect (state + localStorage).
 */

import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setPlatformNamespaceSelection } from '@platform/lib/utils/platform-namespace.js';

export function seedCompanyNamespaceSelection(companyId: string, namespace: string, userId = 'u-test'): void {
    getPlatformBus().dispatch(
        CoreEvents.AUTH_USER_LOADED,
        { user: { user_id: userId, name: 'Test User', company_id: companyId } },
        { source: 'system' },
    );
    setPlatformNamespaceSelection(companyId, namespace);
}
