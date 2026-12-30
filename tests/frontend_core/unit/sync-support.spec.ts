import {openMailMessage} from '@platform/lib/utils/mail-deeplink.js';
import {errorFeedback, supportDiagnostic} from '@platform/lib/utils/support-diagnostic.js';
import {describe, expect, it} from 'vitest';
import {channelMatchesSearch, resolveChannelTitle, resolveDisplayName, supportIdentity, supportSide, supportStatusKey} from '../../../apps/sync/ui/_helpers/sync-id-resolvers.js';
import {documentationService} from '@platform/lib/utils/documentation-url.js';
import {supportSearch} from '@platform/lib/utils/linked-objects.js';
import {isTerminalWorkItemState} from '@platform/lib/utils/work-item-state.js';

describe('Support addressees', () => {
    it('uses the same receipt and question state labels in history, threads and messages', () => {
        for (const state of [null, undefined]) expect(supportStatusKey(state)).toBe('support.status_sent');
        for (const state of ['open', 'in_progress', 'blocked', 'done', 'cancelled', 'failed']) {
            expect(supportStatusKey(state)).toBe(`support.status_${state}`);
        }
    });

    it('opens the role inbox before targeting the exact message, without a subject or text', () => {
        const events: unknown[] = [];
        openMailMessage({dispatch(type, payload) {
            events.push([type, payload]);
            return null;
        }}, 'support-binding', '36');
        expect(events).toEqual([
            ['ui/modal/open', {kind: 'platform.mail', props: {}}],
            ['mail/session/open_from_notification', {mailbox_binding_id: 'support-binding', uid: '36'}],
        ]);
    });


    const channel = {
        type: 'support', name: 'Поддержка', company_id: 'tenant', owner_company_name: ' Atelier ',
        owner_company_subdomain: ' north ',
    };

    it('routes help through public scenario indexes and never uses an arbitrary path', () => {
        expect(documentationService('documents')).toBe('office');
        expect(documentationService('linnex-agent')).toBe('desktop');
        expect(documentationService('worktracker')).toBe('worktracker');
        expect(documentationService('wiki')).toBe('wiki');
        expect(documentationService('wiki/../../secret')).toBeUndefined();
        expect(documentationService('grafana')).toBeUndefined();
    });

    it('keeps only catalog service identifiers when switching audiences', () => {
        expect(supportSearch('wiki')).toBe('?from=wiki');
        expect(supportSearch('worktracker', true)).toBe('?from=worktracker&private=1');
        expect(supportSearch('sync', true)).toBe('?private=1');
        expect(supportSearch('wiki?access_token=secret')).toBe('');
        expect(supportSearch('https://invalid.example/path')).toBe('');
        expect(supportSearch(null)).toBe('');
        expect(supportSearch('documents', true, 'upload')).toBe('?from=documents&topic=upload&private=1');
        expect(supportSearch('frontend', false, 'topup')).toBe('?from=frontend&topic=topup');
        expect(supportSearch('frontend', false, 'upload')).toBe('?from=frontend');
        expect(supportSearch('documents', true, 'upload&secret=x')).toBe('?from=documents&private=1');
        expect(supportSearch('fake', true, 'topup')).toBe('?private=1');
    });

    it('uses the active company, including an operator who is also a customer', () => {
        const shared = supportIdentity(channel);
        const personal = supportIdentity({...channel, support_requester_id: 'p7'});
        expect(supportSide(null, 'tenant', 'p7')).toBeNull();
        expect(supportSide(shared, null, 'p7')).toBeNull();
        expect(supportSide(shared, 'tenant', undefined)).toBeNull();
        expect(supportSide(shared, 'tenant', 'p7', 'p8')).toBe('customer');
        expect(supportSide(shared, 'system', 'p7', 'p8')).toBe('operator');
        expect(supportSide(shared, 'system', 'p7', 'p7')).toEqual({id:'tenant', name:'Atelier'});
        expect(supportSide(shared, 'other', 'p7')).toEqual({id:'tenant', name:'Atelier'});
        expect(supportSide(personal, 'tenant', 'p7')).toBe('customer');
        expect(supportSide(personal, 'system', 'p7')).toEqual({id:'tenant', name:'Atelier'});
        expect(supportSide(personal, 'system', 'p8')).toBe('operator');
        expect(supportSide(personal, 'tenant', 'p8')).toEqual({id:'system', name:'System'});
    });

    it('uses the same address search for the inbox and forwarding', () => {
        for (const q of ['', '  @NORTH ', 'TENANT', 'Atelier', 'support']) {
            expect(channelMatchesSearch(channel, q, 'Support')).toBe(true);
        }
        expect(channelMatchesSearch({...channel, support_requester_id:'ana'}, 'ana', 'Support')).toBe(true);
        expect(channelMatchesSearch(channel, 'south', 'Support')).toBe(false);
        expect(channelMatchesSearch({type:'group', name:'Notes'}, 'notes', 'Support')).toBe(true);
        expect(channelMatchesSearch({type:'direct', peer:{display_name:'Eva'}}, 'eva', 'Support')).toBe(true);
    });

    it('never sends users to an anonymous company or trusts the channel label', () => {
        for (const bad of [null, {}, {...channel, company_id: undefined}, {...channel, owner_company_name: ' '},
            {...channel, owner_company_name: undefined}]) {
            expect(supportIdentity(bad)).toBeNull();
            expect(resolveChannelTitle(bad)).toBe('');
        }
        expect(resolveChannelTitle(channel)).toBe('Atelier · @north');
        expect(supportIdentity(channel)?.audienceKey).toBe('support.audience');
        expect(supportIdentity({...channel, company_id: 'system'})?.audienceKey).toBe('support.internal');
        expect(resolveChannelTitle({...channel, owner_company_subdomain: null})).toBe('Atelier · #tenant');
    });

    it('keeps the person distinct from the company even when the display name is unavailable', () => {
        const personal = {...channel, support_requester_id: 'p7'};
        expect(supportIdentity(personal)?.audienceKey).toBe('support.private_audience');
        expect(resolveChannelTitle(personal)).toBe('Atelier · @north · p7');
        expect(resolveChannelTitle({...personal, support_requester_name: ' '})).toBe('Atelier · @north · p7');
        expect(resolveChannelTitle({...personal, support_requester_name: ' Eva '})).toBe('Atelier · @north · Eva');
    });

    it('preserves direct, group and sender identities', () => {
        expect(resolveDisplayName(null)).toBe('');
        expect(resolveDisplayName({})).toBe('');
        expect(resolveDisplayName({name: 'Ana', user_id: '1'})).toBe('Ana');
        expect(resolveDisplayName({name: '', display_name: 'Ana'})).toBe('Ana');
        expect(resolveDisplayName({display_name: '', user_id: '2'})).toBe('2');
        expect(resolveChannelTitle({type: 'direct', peer: {display_name: 'Ana'}})).toBe('Ana');
        expect(resolveChannelTitle({type: 'direct', peer: {user_id: '2'}})).toBe('2');
        expect(resolveChannelTitle({type: 'direct', peer: {display_name: ''}})).toBe('');
        expect(resolveChannelTitle({type: 'group', name: 'Studio'})).toBe('Studio');
        expect(resolveChannelTitle({name: '', channel_id: 'team'})).toBe('team');
    });

    it('has a single definition of a closed question for Worktracker and Sync', () => {
        for (const state of ['cancelled', 'failed', 'done']) expect(isTerminalWorkItemState(state)).toBe(true);
        for (const state of ['open', 'in_progress', 'blocked', undefined]) expect(isTerminalWorkItemState(state)).toBe(false);
    });
});


describe('Safe support diagnostic', () => {
    it('selects only a valid trace ID, never the URL, headers or message body', () => {
        const trace_id = 'e21b1a7d51a840e2b40256fbb3447219';
        const request_id = '12345678-9abc-4def-82aa-001122334455';
        const data = {trace_id, request_id, message: 'Failure', body: 'SECRET', url: '/private'};
        const toast = errorFeedback('test:failed', data);
        expect(toast.diagnostic).toBe(trace_id);
        expect(toast.duration).toBe(15000);
        expect(JSON.stringify(toast)).not.toContain('SECRET');
        expect(errorFeedback('x', {...data, trace_id: 'text'}).diagnostic).toBe(request_id);
        expect(errorFeedback('x', {message: 'x'})).not.toHaveProperty('diagnostic');
        for (const id of [null, 123, '0'.repeat(32), 'a'.repeat(33), trace_id + '/token', '<img>']) {
            expect(supportDiagnostic(id)).toBeNull();
        }
    });
});
