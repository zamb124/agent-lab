/**
 * Слайс PWA.
 *
 * Поля state.pwa:
 *   pushPermission:    'default' | 'granted' | 'denied'
 *   pushRegistered:    boolean
 *   pushSubscriptionId:      string|null
 *   installAvailable:  boolean
 *   installed:         boolean
 *   updateAvailable:   boolean
 *   deploymentVersion: string|null
 */

import { CoreEvents } from '../contract.js';
import type { PlatformEvent } from '../contract.js';

export interface PwaState {
    pushPermission: 'default' | 'granted' | 'denied';
    pushRegistered: boolean;
    pushSubscriptionId: string | null;
    installAvailable: boolean;
    installed: boolean;
    updateAvailable: boolean;
    deploymentVersion: string | null;
}
import { PWA_EVENTS } from '../effects/pwa.effect.js';
import { payloadFields } from '../payload.js';

export const initialPwaState: PwaState = Object.freeze({
    pushPermission: 'default',
    pushRegistered: false,
    pushSubscriptionId: null,
    installAvailable: false,
    installed: false,
    updateAvailable: false,
    deploymentVersion: null,
});

export function pwaReducer(state: PwaState = initialPwaState, event: PlatformEvent): PwaState {
    switch (event.type) {
        case CoreEvents.PWA_PUSH_PERMISSION_REQUESTED: {
            const perm = (payloadFields(event)).permission;
            if (perm !== 'default' && perm !== 'granted' && perm !== 'denied') return state;
            return state.pushPermission === perm ? state : { ...state, pushPermission: perm };
        }
        case CoreEvents.PWA_PUSH_REGISTERED: {
            const id = payloadFields(event).subscription_id;
            return { ...state, pushRegistered: true, pushSubscriptionId: typeof id === 'string' ? id : null };
        }
        case CoreEvents.AUTH_LOGGED_OUT:
        case PWA_EVENTS.PUSH_UNSUBSCRIBED:
            return { ...state, pushRegistered: false, pushSubscriptionId: null };
        case CoreEvents.PWA_INSTALL_AVAILABLE:
            return state.installAvailable ? state : { ...state, installAvailable: true };
        case CoreEvents.PWA_INSTALLED:
            return state.installed ? state : { ...state, installed: true, installAvailable: false };
        case CoreEvents.PWA_UPDATE_AVAILABLE:
            return state.updateAvailable ? state : { ...state, updateAvailable: true };
        case PWA_EVENTS.DEPLOYMENT_VERSION_LOADED: {
            const version = (payloadFields(event)).version;
            if (typeof version !== 'string' || !version || version === state.deploymentVersion) return state;
            return { ...state, deploymentVersion: version };
        }
        default:
            return state;
    }
}
