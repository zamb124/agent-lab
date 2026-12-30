import type { PlatformElement } from '../platform-element/index.js';
import { CoreEvents } from '../events/contract.js';
import { MAIL_EVENTS } from '../events/reducers/mail.js';

/** Один путь к входящему письму из уведомления или рабочей очереди. */
export function openMailMessage(host: Pick<PlatformElement, 'dispatch'>, bindingId: string, uid: string): void {
    host.dispatch(CoreEvents.UI_MODAL_OPEN, {kind: 'platform.mail', props: {}});
    host.dispatch(MAIL_EVENTS.OPEN_FROM_NOTIFICATION, {mailbox_binding_id: bindingId, uid});
}
