import { fixture, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { ensureTokensLoaded, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { secretsVariablesResource } from '@platform/lib/events/resources/secrets-variables.resource.js';
import { secretsVariableVersionsLoadOp } from '@platform/lib/events/resources/secrets-variable-versions.resource.js';
import { secretsVariablesResolveOp } from '@platform/lib/events/resources/secrets-variables-resolve.resource.js';
import '@platform/lib/components/platform-modal-stack.js';
import '@platform/lib/components/variables/platform-company-variables-panel.js';
import '@platform/lib/components/variables/platform-variable-resolve-preview.js';
import '@platform/lib/components/variables/platform-variable-scopes-editor.js';
import '@platform/lib/components/variables/platform-variable-secret-policy.js';
import '@platform/lib/components/variables/platform-variable-value-editor.js';
import '@platform/lib/components/platform-variables-panel.js';
import '@platform/lib/components/variables/platform-company-variable-editor-modal.js';

describe('platform variable-editing', function () {
    this.timeout(15000);
    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus({ factories: [secretsVariablesResource, secretsVariableVersionsLoadOp, secretsVariablesResolveOp] });
        await ensureTokensLoaded();
    });

    const originalRequest = platformWs.request;
    afterEach(() => { platformWs.request = originalRequest; });

    function change(field: Element, value: string): void {
        field.dispatchEvent(new CustomEvent('change', { bubbles: true, composed: true, detail: { value } }));
    }

    function variable(key: string, text: string, secret = false) {
        return { variable_key: key, company_id: 'acme', version: 1, secret, resolvable: true,
            payload: { base: { value_kind: 'static', value: text }, scopes: [] } };
    }

    it('masks company secrets and keeps the row and action attached to the same key across a sort', async () => {
        const a = variable('A', 'private-text', true);
        const b = variable('B', 'public-text');
        let items = [a, b];
        platformWs.request = async () => ({ items, total: 2, offset: 0, limit: 20 });
        const panel = await fixture<TestEl>(html`<platform-company-variables-panel></platform-company-variables-panel>`);
        const root = shadow(panel);
        await waitUntil(() => root.textContent?.includes('public-text') === true);
        expect(root.innerHTML).not.to.include('private-text');
        const row = qs(root, 'tbody tr');
        items = [b, a];
        panel._variables.load();
        await waitUntil(() => qs(root, 'tbody tr code').textContent === 'B');
        expect(qsa(root, 'tbody tr')[1]).to.equal(row);
        expect(qs(row, 'code').textContent).to.equal('A');
    });

    it('ignores late results, hides secrets and clears the preview on a company switch', async () => {
        const pending: Array<(response: Record<string, unknown>) => void> = [];
        platformWs.request = () => new Promise(resolve => pending.push(resolve));
        const el = await fixture<TestEl>(html`<platform-variable-resolve-preview></platform-variable-resolve-preview>`);
        const root = shadow(el);
        const first = el._runPreview();
        await waitUntil(() => pending.length === 1);
        change(qsa(root, 'platform-field')[1]!, 'team');
        await elementUpdated(el);
        const second = el._runPreview();
        await waitUntil(() => pending.length === 2);
        pending[1]!({ items: [variable('A', 'current'), variable('B', 'forbidden', true)] });
        await second;
        pending[0]!({ items: [variable('A', 'obsolete')] });
        await first;
        await elementUpdated(el);
        expect(root.textContent).to.include('current');
        expect(root.innerHTML).not.to.match(/obsolete|forbidden/);
        getPlatformBus().dispatch(CoreEvents.AUTH_COMPANY_SWITCHED, { company_id: 'other' });
        await elementUpdated(el);
        expect(root.textContent).not.to.include('current');
    });

    it('changes only the targeted scope and removes stale match operands', async () => {
        const scope = { priority: 1, match: [{ field: 'var', ref_key: 'old', op: 'eq' }] };
        const el = await fixture<TestEl>(html`<platform-variable-scopes-editor
            .scopes=${[scope, scope]}></platform-variable-scopes-editor>`);
        const changes: unknown[] = [];
        el.addEventListener('change', e => changes.push((e as CustomEvent).detail));
        change(qsa(qsa(shadow(el), '.scope-card')[1]!, 'platform-field')[2]!, 'namespace');
        expect(changes).to.deep.equal([{ scopes: [scope, { priority: 1,
            match: [{ field: 'namespace', op: 'eq', ref_key: null, value: null }] }] }]);
    });

    it('exposes the chosen secret policy and prevents changes in a restricted view', async () => {
        const el = await fixture<TestEl>(html`<platform-variable-secret-policy secret readonly
            scope="user"></platform-variable-secret-policy>`);
        const changes: unknown[] = [];
        el.addEventListener('change', e => changes.push((e as CustomEvent).detail));
        const cards = qsa(shadow(el), 'button');
        expect(cards[1]!.getAttribute('aria-pressed')).to.equal('true');
        cards[0]!.click();
        expect(changes).to.be.empty;
        el.readonly = false;
        await elementUpdated(el);
        cards[1]!.click();
        cards[2]!.click();
        expect(changes).to.deep.equal([{ secret: true, scope: 'agent' }]);
    });

    it('publishes one typed change per edit and preserves both drafts when switching kind', async () => {
        const el = await fixture<TestEl>(html`<platform-variable-value-editor
            value="literal" expression="original"></platform-variable-value-editor>`);
        const changes: unknown[] = [];
        el.addEventListener('change', e => {
            const detail = (e as CustomEvent).detail;
            changes.push(detail);
            el.valueKind = detail.value_kind;
            el.expression = detail.expression;
        });
        const tabs = qsa(shadow(el), 'button');
        tabs[1]!.click();
        await elementUpdated(el);
        change(qs(shadow(el), 'platform-field'), 'fixed');
        tabs[0]!.click();
        await elementUpdated(el);
        expect(changes).to.have.length(3);
        expect(changes[2]).to.deep.equal({ value_kind: 'static', value: 'literal', expression: 'fixed' });
        expect(qs(shadow(el), 'platform-field').value).to.equal('literal');
        el.readonly = true;
        await elementUpdated(el);
        const disabled = qsa(shadow(el), 'button.filter-tag:disabled');
        expect(disabled).to.have.length(2);
        expect(qs(shadow(el), '[aria-pressed=true]').textContent).to.equal(tabs[0]!.textContent);
        disabled[1]!.click();
        expect(changes).to.have.length(3);
    });

    it('keeps the draft with its key on a neighbor update and forgets it on access loss', async () => {
        const token = { secret: true, value: 'token-value' };
        const el = await fixture<TestEl>(html`<platform-variables-panel
            .variables=${{ TOKEN: token }}></platform-variables-panel>`);
        const field = qs(shadow(el), '.field-value platform-field');
        change(field, 'unsaved-value');
        el.variables = { FIRST: 'new', TOKEN: token };
        await elementUpdated(el);
        expect(qsa(shadow(el), '.field-value platform-field')[1]).to.equal(field);
        expect(field.value).to.equal('unsaved-value');
        el.readonly = true;
        await elementUpdated(el);
        expect(field.value).to.equal('***');
        expect(qsa(shadow(el), '.secret-toggle')).to.be.empty;
        expect(shadow(el).innerHTML).not.to.match(/token-value|unsaved-value/);
    });

    it('retains the modal draft and rejects a duplicate save during a failed write', async () => {
        await fixture(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.company_variable_editor', props: {} });
        await waitUntil(() => document.querySelector('platform-company-variable-editor-modal') !== null);
        const el = qs(document, 'platform-company-variable-editor-modal');
        await elementUpdated(el);
        change(qs(shadow(el), 'platform-field'), 'TOKEN');
        const editor = qs(shadow(el), 'platform-variable-value-editor');
        change(qs(shadow(editor), 'platform-field'), 'pending');
        let writes = 0;
        el._variables.create = async () => { writes++; throw new Error('access denied'); };
        const first = el._performSave().catch((error: Error) => error.message);
        await el._performSave();
        expect(await first).to.equal('access denied');
        await elementUpdated(el);
        expect(writes).to.equal(1);
        expect(el.open && el.isDirty && !el.loading).to.be.true;
        expect(qs(shadow(editor), 'platform-field').value).to.equal('pending');
        el.closeAfterSave();
    });
});
