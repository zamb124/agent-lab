import { resetPlatformState } from '../helpers/reset.js';
import { bootstrapPlatformBus, collectFactories, getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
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
import syncEn from '../../../../core/i18n/translations/en/sync.json' with { type: 'json' };

const FACTORIES = [
    channelsResource,
    companyMembersResource,
    chatUiResource,
    callUiResource,
    channelCreateAdhocCallOp,
    callInviteOp,
    callAcceptOp,
    presenceResource,
];

export function seedSyncTranslations() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, sync: syncEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'sync' },
        { source: 'system' },
    );
}

export function bootstrapChatList(): void {
    resetPlatformState();
    setDefaultI18nNamespace('sync');
    for (const factory of FACTORIES) registerFactory(factory);
    const collected = collectFactories(FACTORIES);
    bootstrapPlatformBus({
        baseUrl: '',
        routes: [],
        slices: collected.slices,
        effects: [],
    });
    seedSyncTranslations();
}
