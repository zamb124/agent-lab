import { describe, expect, it, beforeEach, afterEach } from 'vitest';
import {
    setPlatformBrandBootstrap,
} from '../../../../core/frontend/static/lib/utils/platform-brand.js';
import { productLogoSrc, serviceLogoSrc } from '../../../../core/frontend/static/lib/utils/platform-services-catalog.js';
import { getPlatformI18nVars } from '../../../../core/frontend/static/lib/utils/platform-i18n-vars.js';
import { translate } from '../../../../core/frontend/static/lib/events/effects/i18n.effect.js';
import { mergePlatformI18nVars } from '../../../../core/frontend/static/lib/utils/platform-i18n-vars.js';

const LINNEX_BRAND = {
    isProduction: true,
    baseDomain: 'linnex.io',
    portSuffix: '',
    protocol: 'https',
    platformName: 'Linnex',
    supportEmail: 'support@linnex.io',
    logoPath: '/static/core/assets/service_logos/frontend_logo.svg',
    apexOrigin: 'https://linnex.io/',
    supportedDomains: ['linnex.io', 'linnex.io'],
    modelsProductName: 'Linnex Local Models',
    voiceProductName: 'Linnex Voice',
    llmsDisplayLabel: 'Linnex LLMs',
    flowsProductLabel: 'Linnex Flows',
};

describe('platform brand UI vars (linnex.io)', () => {
    beforeEach(() => {
        setPlatformBrandBootstrap(LINNEX_BRAND);
    });

    afterEach(() => {
        if (typeof window !== 'undefined') {
            delete window.__PLATFORM_BRAND__;
        }
    });

    it('uses the default logo for an unbranded preview and respects a custom logo', () => {
        setPlatformBrandBootstrap({ ...LINNEX_BRAND, logoPath: '' });
        expect(serviceLogoSrc('frontend')).toBe(productLogoSrc('frontend'));
        expect(serviceLogoSrc('grafana')).toBe(productLogoSrc('frontend'));
        setPlatformBrandBootstrap({ ...LINNEX_BRAND, logoPath: '/custom.svg' });
        expect(serviceLogoSrc('frontend')).toBe('/custom.svg');
        expect(serviceLogoSrc('grafana')).toBe('/custom.svg');
    });

    it('exposes linnex support email and wordmark source', () => {
        const vars = getPlatformI18nVars();
        expect(vars.platformName).toBe('Linnex');
        expect(vars.supportEmail).toBe('support@linnex.io');
        expect(vars.platformName.toUpperCase()).toBe('LINNEX');
        expect(vars.modelsProductName).toBe('Linnex Local Models');
    });

    it('shows the platform model name in the Router console', () => {
        const state = {
            locale: 'en',
            defaultNamespace: 'frontend',
            translations: { en: { frontend: { console_sidebar: { inference_service: '{modelsProductName}' } } } },
        };
        expect(translate(state, 'console_sidebar.inference_service', mergePlatformI18nVars(undefined), 'frontend'))
            .toBe('Linnex Local Models');
    });
});
