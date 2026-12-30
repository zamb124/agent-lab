import {CoreEvents} from '@platform/lib/events/index.js';
import {isPlainRecord} from '@platform/lib/events/payload.js';
import {platformWs, WsTransportError} from '@platform/lib/events/effects/ws.effect.js';
import '@platform/lib/components/platform-modal-stack.js';
import {chatUiResource} from '../../../../apps/sync/ui/events/resources/chat-ui.resource.js';
import {companyMembersResource} from '../../../../apps/sync/ui/events/resources/members.resource.js';
import {channelsResource} from '../../../../apps/sync/ui/events/resources/channels.resource.js';
import {messagesForwardOp} from '../../../../apps/sync/ui/events/resources/messages.resource.js';
import {callAcceptOp, callUiResource} from '../../../../apps/sync/ui/events/resources/calls.resource.js';
import {presenceResource} from '../../../../apps/sync/ui/events/resources/presence.resource.js';
import '../../../../apps/sync/ui/modals/sync-forward-modal.js';
import {bootstrapLocalizedTestBus} from '../helpers/reset.js';
import {fixture, fixtureCleanup, html, expect, waitUntil} from '../helpers/render.js';
import {type TestEl} from '../helpers/dom.js';

describe('Forward to support', () => {
    const original = platformWs.request;
    afterEach(() => {
        platformWs.request = original;
        document.querySelectorAll('sync-forward-modal, platform-modal-stack').forEach(node => node.remove());
        fixtureCleanup();
    });

    it('checks the audience and resumes only the failed part of a multi-message forward', async () => {
        const bus = await bootstrapLocalizedTestBus('sync', {
            factories:[channelsResource, companyMembersResource, messagesForwardOp, chatUiResource, presenceResource, callUiResource, callAcceptOp],
        });
        bus.dispatch(CoreEvents.AUTH_USER_LOADED, {user:{user_id:'anna', company_id:'north'}});
        const channel = {
            channel_id:'own', type:'support', namespace:'default', is_private:false, name:'Поддержка',
            created_at:'2026-02-01T10:00:00Z', created_by_user_id:'anna', company_id:'north',
            owner_company_name:'Север', owner_company_subdomain:'north',
        };
        bus.dispatch(channelsResource.events.LIST_LOADED, {items:[
            channel, {...channel, channel_id:'foreign', company_id:'south'},
            {...channel, channel_id:'private', support_requester_id:'alex'},
            {...channel, channel_id:'missing', owner_company_name:null},
        ]}, {source:'local'});
        const attempts: Record<string, unknown>[] = [];
        platformWs.request = ({type,payload}) => {
            if (type !== 'sync/messages/forward_requested' || !isPlainRecord(payload)) throw new Error(type);
            attempts.push(payload);
            if (attempts.length === 2) return Promise.reject(new WsTransportError('offline', 'unavailable'));
            return Promise.resolve({local_id:payload.local_id, channel_id:payload.to_channel_id});
        };
        await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        bus.dispatch(CoreEvents.UI_MODAL_OPEN, {kind:'sync.forward', props:{
            message:{channel_id:'source', batch_message_ids:['first','second']}, skipEnterMotion:true,
        }});
        const root = () => document.querySelector('sync-forward-modal')?.shadowRoot;
        await waitUntil(() => !!root()?.querySelector('.form-item'));
        const options = root()!.querySelectorAll<HTMLButtonElement>('.form-item');
        expect(options.length).to.equal(1);
        expect(options[0]!.getAttribute('aria-label')).to.include('@north');
        options[0]!.click();
        await waitUntil(() => !!root()?.querySelector('.audience'));
        const confirm = () => root()!.querySelector<HTMLElement>('platform-button[variant=primary]')!.click();
        confirm();
        await waitUntil(() => !!root()?.querySelector('[role=alert]'));
        expect(attempts.map(row => row.message_id)).to.deep.equal(['first','second']);
        confirm();
        await waitUntil(() => attempts.length === 3);
        expect(attempts[2]).to.deep.equal(attempts[1]);
        expect(attempts[2]!.local_id).not.to.equal(attempts[0]!.local_id);
        await waitUntil(() => !root());
    });
});
