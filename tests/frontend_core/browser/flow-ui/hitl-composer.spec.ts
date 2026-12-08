/**
 * Композер оператора HITL: ввод текста, send-label по режиму, событие отправки
 * с текстом и файлами, очистка черновика после отправки.
 */

import { elementUpdated, expect, fixture, html } from '../helpers/render.js';
import '@platform/lib/flow-ui/components/flow-ui-hitl-composer.js';
import type { FlowUIHitlComposer } from '@platform/lib/flow-ui/components/flow-ui-hitl-composer.js';

async function composerFixture(mode: string | null = 'takeover'): Promise<FlowUIHitlComposer> {
    const el = await fixture<FlowUIHitlComposer>(html`<flow-ui-hitl-composer locale="ru" .hitlMode=${mode}></flow-ui-hitl-composer>`);
    await elementUpdated(el);
    return el;
}

describe('flow-ui-hitl-composer', () => {
    it('рендерит textarea и кнопку отправки с label режима takeover', async () => {
        const el = await composerFixture('takeover');
        const textarea = el.shadowRoot?.querySelector('textarea');
        const button = el.shadowRoot?.querySelector<HTMLButtonElement>('button.hitl-host-send');
        expect(textarea).to.exist;
        expect(button).to.exist;
        expect(button?.textContent?.trim()).to.not.equal('');
        expect(button?.disabled).to.equal(true);
    });

    it('кнопка активна после ввода текста и событие несёт текст с очисткой черновика', async () => {
        const el = await composerFixture('takeover');
        const textarea = el.shadowRoot?.querySelector<HTMLTextAreaElement>('textarea');
        expect(textarea).to.exist;
        textarea!.value = 'ответ оператора';
        textarea!.dispatchEvent(new Event('input'));
        await elementUpdated(el);
        const button = el.shadowRoot?.querySelector<HTMLButtonElement>('button.hitl-host-send');
        expect(button?.disabled).to.equal(false);

        const sent: Array<{ text: string; files: File[] }> = [];
        el.addEventListener('hitl-composer-send', (event) => {
            sent.push((event as CustomEvent).detail as { text: string; files: File[] });
        });
        button!.click();
        await elementUpdated(el);
        expect(sent).to.have.length(1);
        expect(sent[0]!.text).to.equal('ответ оператора');
        expect(sent[0]!.files).to.deep.equal([]);
        expect(textarea!.value).to.equal('');
    });

    it('single_reply режим даёт свой send-label', async () => {
        const el = await composerFixture('single_reply');
        const takeover = await composerFixture('takeover');
        const labelSingle = el.shadowRoot?.querySelector('button.hitl-host-send')?.textContent?.trim();
        const labelTakeover = takeover.shadowRoot?.querySelector('button.hitl-host-send')?.textContent?.trim();
        expect(labelSingle).to.exist;
        expect(labelSingle).to.not.equal(labelTakeover);
    });

    it('null режим не падает при рендере', async () => {
        const el = await composerFixture(null);
        await elementUpdated(el);
        expect(el.shadowRoot?.querySelector('textarea')).to.exist;
    });
});
