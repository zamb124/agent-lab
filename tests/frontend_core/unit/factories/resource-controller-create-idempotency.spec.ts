/**
 * Сериализованный create: ResourceController + slice createResourceCollection.
 * Инварианты: второй `create()` не уходит в bus; источник правды — reducer после
 * первого `dispatch` (тот же тик, до async effect). Соответствует слоям
 * ui_events: dispatch → reducer → state → controller.
 */

import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import { createResourceCollection } from '@platform/lib/events/factories/resource-collection.js';
import type { ResourceCollectionOptions } from '@platform/lib/events/factories/resource-collection.js';
import { ResourceController } from '@platform/lib/base/use-resource.js';
import type { ControllerHost } from '@platform/lib/base/use-resource.js';
import { installDomShim } from '../../helpers/dom-shim.js';
import { resetPlatformBusForTests, setPlatformBus, getPlatformBus } from '@platform/lib/events/bus-singleton.js';
import type { PlatformBusLike } from '@platform/lib/events/bus-singleton.js';
import { resetFactories } from '../../helpers/factory-fixtures.js';
import { EventBus } from '@platform/lib/events/bus.js';
import { EventLog } from '@platform/lib/events/log.js';
import { buildPlatformReducer } from '@platform/lib/events/reducers/index.js';
import type { SliceDef } from '@platform/lib/events/reducers/index.js';

interface TestController {
    hostConnected?(): void;
}

interface TestHost extends ControllerHost {
    controllers: TestController[];
}

let dom: ReturnType<typeof installDomShim>;

const baseResOpts = (): ResourceCollectionOptions => ({
    name: 'svc/res_items',
    baseUrl: '/api/res_items',
    idField: 'id',
    operations: ['list', 'create', 'update', 'remove', 'get'],
    toastKeys: {
        create: 'svc:res_items.created',
        update: 'svc:res_items.updated',
        remove: 'svc:res_items.removed',
    },
});

function _buildPlatformBus(slices: Record<string, SliceDef>) {
    const { reducer, initialState } = buildPlatformReducer(slices);
    const log = new EventLog({ devMode: true });
    const bus = new EventBus({ reducer, initialState, log });
    return { bus, events: () => log.snapshot() };
}

function _makeHost(bus: PlatformBusLike): TestHost {
    const host: TestHost = {
        bus,
        controllers: [],
        addController(ctl: TestController) {
            host.controllers.push(ctl);
        },
        requestUpdate() {},
    };
    return host;
}

function _connectAll(host: TestHost): void {
    for (const c of host.controllers) {
        c.hostConnected?.();
    }
}

beforeEach(() => {
    dom = installDomShim();
    resetFactories();
    resetPlatformBusForTests();
});

afterEach(() => {
    resetPlatformBusForTests();
    resetFactories();
    dom.uninstall();
});

describe('ResourceController.create: идемпотентность до async effect', () => {
    it('createAndWait ignores unrelated completions and returns only the confirmed id', async () => {
        const r = createResourceCollection(baseResOpts());
        const { bus, events } = _buildPlatformBus({ [r.sliceKey]: r.slice });
        setPlatformBus(bus);
        const host = _makeHost(bus);
        const ctl = new ResourceController(host, r);
        _connectAll(host);
        const pending = ctl.createAndWait({ name: 'first' });
        expect(await ctl.createAndWait({ name: 'again' })).toBeNull();
        const request = events().find(e => e.type === r.events.CREATE_REQUESTED);
        if (!request) throw new Error('missing create request');
        bus.dispatch(r.events.CREATED, { item: { id: 'other' } }, { causation_id: 'elsewhere' });
        bus.dispatch(r.events.CREATED, { item: { id: 'mine' } }, { causation_id: request.id });
        expect(await pending).toBe('mine');
        const failed = ctl.createAndWait({ name: 'new' });
        const retry = events().filter(e => e.type === r.events.CREATE_REQUESTED).at(-1);
        if (!retry) throw new Error('missing retry');
        bus.dispatch(r.events.CREATE_FAILED, { message: 'conflict' }, { causation_id: retry.id });
        expect(await failed).toBeNull();
    });

    it('второй create() возвращает undefined и не добавляет событие CREATE_REQUESTED', () => {
        const r = createResourceCollection(baseResOpts());
        const { bus, events } = _buildPlatformBus({ [r.sliceKey]: r.slice });
        setPlatformBus(bus);
        const host = _makeHost(bus);
        const ctl = new ResourceController(host, r, { autoload: false });
        _connectAll(host);

        const first = ctl.create({ name: 'a' });
        expect(typeof first).toBe('object');
        expect(first).not.toBeNull();
        expect(ctl.createInFlight).toBe(true);

        const second = ctl.create({ name: 'b' });
        expect(second).toBeUndefined();

        const createRequested = events().filter((e) => e.type === r.events.CREATE_REQUESTED);
        expect(createRequested).toHaveLength(1);
    });

    it('после CREATED в reducer (симуляция) второй create() снова диспатчит', () => {
        const r = createResourceCollection(baseResOpts());
        const { bus, events } = _buildPlatformBus({ [r.sliceKey]: r.slice });
        setPlatformBus(bus);
        const host = _makeHost(bus);
        const ctl = new ResourceController(host, r, { autoload: false });
        _connectAll(host);

        ctl.create({ name: 'first' });
        bus.dispatch(
            r.events.CREATED,
            { item: { id: 'i1', name: 'first' } },
            { source: 'http' },
        );
        expect(ctl.createInFlight).toBe(false);

        ctl.create({ name: 'second' });
        const n = events().filter((e) => e.type === r.events.CREATE_REQUESTED).length;
        expect(n).toBe(2);
    });
});

describe('ResourceController.autoload: отложенный запуск до bus (DSD-гидратация)', () => {
    it('два представления WS-списка ждут один запрос, явная загрузка работает отдельно', () => {
        const r = createResourceCollection({ ...baseResOpts(), transport: 'ws', wsTimeoutMs: 5000 });
        const { bus, events } = _buildPlatformBus({ [r.sliceKey]: r.slice });
        setPlatformBus(bus);
        const host = _makeHost(bus);
        const first = new ResourceController(host, r, { autoload: true });
        new ResourceController(host, r, { autoload: true });
        _connectAll(host);
        const loads = () => events().filter(e => e.type === r.events.LIST_REQUESTED);
        expect(loads()).toHaveLength(1);
        first.load();
        expect(loads()).toHaveLength(2);
    });

    it('hostConnected без bus ждёт; setPlatformBus диспатчит LIST_REQUESTED', () => {
        const r = createResourceCollection(baseResOpts());
        const { bus, events } = _buildPlatformBus({ [r.sliceKey]: r.slice });
        const host: TestHost = {
            get bus() {
                return getPlatformBus();
            },
            controllers: [],
            addController(ctl: TestController) {
                host.controllers.push(ctl);
            },
            requestUpdate() {},
        };
        new ResourceController(host, r, { autoload: true });
        _connectAll(host);
        expect(events().filter((e) => e.type === r.events.LIST_REQUESTED)).toHaveLength(0);
        setPlatformBus(bus);
        expect(events().filter((e) => e.type === r.events.LIST_REQUESTED)).toHaveLength(1);
    });
});
