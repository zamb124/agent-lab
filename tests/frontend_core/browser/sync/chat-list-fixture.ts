import { billingQuotesOp } from '@platform/lib/events/resources/billing-quotes.resource.js';
import { PLATFORM_LOCALE_STORAGE_KEY } from '@platform/lib/utils/i18n-initial-locale.js';
import { storageSet } from '@platform/lib/utils/platform-storage.js';
import { resetPlatformState } from '../helpers/reset.js';
import { bootstrapPlatformBus, collectFactories } from '@platform/lib/events/index.js';
import { registerFactory } from '@platform/lib/events/factory-registry.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { channelsResource } from '../../../../apps/sync/ui/events/resources/channels.resource.js';
import { companyMembersResource } from '../../../../apps/sync/ui/events/resources/members.resource.js';
import { chatUiResource } from '../../../../apps/sync/ui/events/resources/chat-ui.resource.js';
import {
    callUiResource,
    channelCreateAdhocCallOp,
    callInviteOp,
    callAcceptOp,
} from '../../../../apps/sync/ui/events/resources/calls.resource.js';
import { presenceResource } from '../../../../apps/sync/ui/events/resources/presence.resource.js';
import { seedSyncTranslations } from './fixtures.js';

const FACTORIES = [
    billingQuotesOp,
    channelsResource,
    companyMembersResource,
    chatUiResource,
    callUiResource,
    channelCreateAdhocCallOp,
    callInviteOp,
    callAcceptOp,
    presenceResource,
];

export function bootstrapChatList(locale: 'ru' | 'en' = 'en'): void {
    resetPlatformState();
    storageSet(PLATFORM_LOCALE_STORAGE_KEY, locale);
    setDefaultI18nNamespace('sync');
    for (const factory of FACTORIES) registerFactory(factory);
    const collected = collectFactories(FACTORIES);
    bootstrapPlatformBus({
        baseUrl: '',
        routes: [],
        slices: collected.slices,
        effects: [],
    });
    seedSyncTranslations(locale);
}
