import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { collectFactories, CoreEvents, registerFactory } from '@platform/lib/events/index.js';
import * as storage from '../../../../apps/frontend/ui/events/resources/company-storages.resource.js';
import '../../../../apps/frontend/ui/components/company-storage-settings.js';
import frontendRu from '../../../../core/i18n/translations/ru/frontend.json' with { type: 'json' };
import platformRu from '../../../../core/i18n/translations/ru/platform.json' with { type: 'json' };
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';
import { fixture, fixtureCleanup, html, expect, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';

describe('Company storage migration', () => {
    afterEach(() => fixtureCleanup());

    it('offers active destinations only and clears selection between sources', async () => {
        resetPlatformState();
        await ensureTokensLoaded();
        const factories = Object.values(storage);
        for (const factory of factories) registerFactory(factory);
        const bus = bootstrapTestBus({ slices: collectFactories(factories).slices, effects: [] });
        bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, {
            locale: 'ru', bundle: { frontend: frontendRu, platform: platformRu },
        }, { source: 'system' });
        bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, {
            locale: 'ru', default_namespace: 'frontend',
        }, { source: 'system' });
        await setViewport({ width: 1120, height: 840 });
        const el = await fixture<TestEl>(html`<company-storage-settings></company-storage-settings>`);
        el.setLocale('ru');
        const storages = [
            { storage_id: 'a', name: 'Архив компании', state: 'active' },
            { storage_id: 'b', name: 'Медиатека', state: 'active' },
            { storage_id: 'c', name: 'Выгруженные документы', state: 'retired' },
        ].map(row => ({ ...row, endpoint_url: 'https://storage.example.org', bucket_name: 'company-' + row.storage_id, region_name: 'ru-1' }));
        bus.dispatch('frontend/company_storages_load/succeeded', { result: { storages, routes: [] } });
        await elementUpdated(el);
        const root = shadow(el);
        const toggles = root.querySelectorAll<HTMLElement>('.actions [aria-expanded]');
        expect(toggles.length).to.equal(3);
        toggles[0]!.click();
        await elementUpdated(el);
        const field = qs<TestEl>(root, '.actions platform-field');
        expect(field.config.values.map((entry: { value: string }) => entry.value)).to.deep.equal(['a', 'b']);
        const start = () => qs<HTMLElement>(root, '.actions [variant="primary"]');
        expect(start().hasAttribute('disabled')).to.equal(true);
        field.dispatchEvent(new CustomEvent('change', { detail: { value: 'b' } }));
        await elementUpdated(el);
        expect(start().hasAttribute('disabled')).to.equal(false);
        for (const width of [1120, 390]) {
            await setViewport({ width, height: 840 });
            await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
            await executeServerCommand('review-screenshot', { path: `/tmp/company-storage-${width}.png` });
            expect(el.scrollWidth).to.be.at.most(el.clientWidth);
        }
        toggles[1]!.click();
        await elementUpdated(el);
        expect(start().hasAttribute('disabled')).to.equal(true);
        expect(qs<TestEl>(root, '.actions platform-field').value).to.equal('');
    });
});
