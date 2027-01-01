import { fixture, fixtureCleanup, html, expect, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { registerFactory, collectFactories } from '@platform/lib/events/index.js';

import { editorResource } from '../../../../apps/flows/ui/events/resources/editor.resource.js';
import { resourcesBundleResource } from '../../../../apps/flows/ui/events/resources/resources-bundle.resource.js';
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';
import {
    codeAllowanceOp, codeAnalyzeOp, codeDebugOp, codeLspSessionOp,
    codeDocumentationOp,
    codeTemplatesOp,
    codeEditorStateOp,
    codeSourceOp,
    codeFlowFunctionsOp,
    codeParseSignatureOp,
    codeValidateOp,
    codeExecuteOp,
} from '../../../../apps/flows/ui/events/resources/code.resource.js';
import { exceptionAbsorbAllowNamesOp, executionLimitsOp } from '../../../../apps/flows/ui/events/resources/metadata.resource.js';
import '../../../../apps/flows/ui/components/nodes/flows-base-node-editor.js';
import { qs, shadow, ensureTokensLoaded, type TestEl } from '../helpers/dom.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import flowsRu from '../../../../core/i18n/translations/ru/flows.json' with { type: 'json' };
import platformRu from '../../../../core/i18n/translations/ru/platform.json' with { type: 'json' };
import '../../../../apps/flows/ui/components/nodes/flows-code-node-editor.js';

const FACTORIES = [
    editorResource,
    resourcesBundleResource,
    platformFileCreateOp,
    codeAllowanceOp, codeAnalyzeOp, codeDebugOp, codeLspSessionOp,
    codeDocumentationOp,
    codeTemplatesOp,
    codeEditorStateOp,
    codeSourceOp,
    codeFlowFunctionsOp,
    codeParseSignatureOp,
    codeValidateOp,
    codeExecuteOp,
    exceptionAbsorbAllowNamesOp,
    executionLimitsOp,
];

function bootstrap() {
    for (const f of FACTORIES) registerFactory(f);
    const collected = collectFactories(FACTORIES);
    return bootstrapTestBus({ slices: collected.slices, effects: [] });
}

describe('flows-base-node-editor dataflow mapping shortcuts', () => {
    beforeEach(() => {
        resetPlatformState();
        bootstrap();
    });
    afterEach(() => fixtureCleanup());

    it('edits only declared defaults on the current tool program', async () => {
        await ensureTokensLoaded();
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, {
            locale: 'ru', bundle: { flows: flowsRu, platform: platformRu },
        }, { source: 'system' });
        bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, {
            locale: 'ru', default_namespace: 'flows',
        }, { source: 'system' });
        await setViewport({ width: 960, height: 740 });
        const prompt = 'Сохрани даты, суммы и сроки оплаты. Приведи цитаты из документа.';
        const node = {
            node_id: 'read_file', tool_id: 'read_file', node_type: 'code', language: 'python', code: 'def run(args, state):\n    return args\n',
            name: 'Чтение файла', description: 'Извлекает текст и изображения из файлов.',
            params: { summarization_prompt: prompt },
            parameters_schema: { properties: {
                file_ids: { type: 'array' },
                vision_prompt: { 'x-tool-setting': 'vision_prompt' },
                vision_model: { 'x-tool-setting': 'vision_model' },
                summarization_prompt: { 'x-tool-setting': 'summarization_prompt' },
                summarization_model: { 'x-tool-setting': 'summarization_model' },
            } },
        };
        const changes: unknown[] = [];
        const editor = await fixture<TestEl>(html`
            <flows-code-node-editor embedded style="height:720px;background:var(--bg-primary)"
                .toolOwner=${'agent'} .nodeId=${node.node_id} .flowId=${'demo'} .branchId=${'base'} .nodeConfig=${node}
                @change=${(event: CustomEvent) => changes.push(event.detail.patch)}
            ></flows-code-node-editor>
        `);
        const root = shadow(editor);
        const ide = qs<HTMLElement>(root, 'flows-code-workbench');
        expect(Reflect.get(ide, 'code')).to.equal(node.code);
        expect(Reflect.get(ide, 'variant')).to.equal('tool');
        expect(Reflect.get(ide, 'scopeKey')).to.equal(JSON.stringify(['demo', 'default', 'agent', node.node_id]));
        const fields = root.querySelectorAll('.tool-defaults platform-field');
        expect(fields.length).to.equal(4);
        const vision = fields.item(1);
        const summary = fields.item(2);
        expect(Reflect.get(summary, 'value')).to.equal(prompt);
        const panel = qs<HTMLElement>(root, '.tool-defaults');
        await elementUpdated(editor);
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        const box = panel.getBoundingClientRect();
        expect(box.width).to.be.greaterThan(0);
        await executeServerCommand('review-screenshot', {
            path: '/tmp/flows-file-defaults.png', x: box.x, y: box.y, width: box.width, height: box.height,
        });
        vision.dispatchEvent(new CustomEvent('change', { detail: { value: 'test:scan' }, bubbles: true }));
        summary.dispatchEvent(new CustomEvent('change', { detail: { value: '' }, bubbles: true }));
        expect(changes).to.deep.equal([
            { params: { summarization_prompt: prompt, vision_model: 'test:scan' } },
            { params: {} },
        ]);
    });

    it('updates one comparison setting and resets only the empty profile', async () => {
        const node = {
            node_id: 'compare_files', tool_id: 'compare_files', node_type: 'code', language: 'python', code: 'def run(args, state):\n    return args\n',
            name: 'Сравнение', description: 'Сравнение редакций',
            params: { analysis: { prompt: 'Сравни суммы' }, recognition: { vision_model: 'test:scan' } },
            parameters_schema: { properties: {
                analysis: { 'x-tool-setting': { fields: { model: 'comparison_model', prompt: 'comparison_prompt' } } },
                recognition: { 'x-tool-setting': { fields: { vision_model: 'vision_model' } } },
            } },
        };
        const changes: unknown[] = [];
        const editor = await fixture<TestEl>(html`
            <flows-code-node-editor embedded .nodeId=${node.node_id} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} @change=${(event: CustomEvent) => changes.push(event.detail.patch)}
            ></flows-code-node-editor>
        `);
        const fields = shadow(editor).querySelectorAll('.tool-defaults platform-field');
        expect(fields.length).to.equal(3);
        expect(Reflect.get(fields.item(1), 'value')).to.equal('Сравни суммы');
        fields.item(0).dispatchEvent(new CustomEvent('change', { detail: { value: 'test:diff' } }));
        fields.item(1).dispatchEvent(new CustomEvent('change', { detail: { value: '' } }));
        expect(changes).to.deep.equal([
            { params: { analysis: { prompt: 'Сравни суммы', model: 'test:diff' }, recognition: { vision_model: 'test:scan' } } },
            { params: { recognition: { vision_model: 'test:scan' } } },
        ]);
        expect(node.params.analysis).to.deep.equal({ prompt: 'Сравни суммы' });
    });

    it('clicks read/write dataflow chips into matching mapping tabs', async () => {
        const node = { node_id: 'n1', node_type: 'llm_node', name: 'N1', input_mapping: {}, output_mapping: {} };
        const dataflowNode = {
            incoming_state: [{ path: 'content', type: 'string', source: 'previous' }],
            writes: [{ path: 'response', type: 'string', source: 'node' }],
            result_keys: ['response'],
        };
        const el = await fixture<TestEl>(html`
            <flows-base-node-editor
                .nodeId=${'n1'}
                .flowId=${'demo'}
                .branchId=${'base'}
                .nodeConfig=${node}
                .flowNodeType=${'llm_node'}
                .flowVariables=${{}}
                .graphNodes=${[]}
                .dataflowNode=${dataflowNode}
            ></flows-base-node-editor>
        `);
        await elementUpdated(el);

        let lastPatch: Record<string, unknown> | null = null;
        el.addEventListener('change', (e) => { lastPatch = (e as CustomEvent).detail.patch; });

        const readButton = qs(shadow(el), '.dataflow-lane:first-child article.dataflow-chip');
        (readButton as TestEl).click();
        expect(lastPatch).to.deep.equal({ input_mapping: { content: '@state:content' } });

        el.nodeConfig = { ...node, ...(lastPatch as unknown as Record<string, unknown>) };
        await elementUpdated(el);

        const writeButton = qs(shadow(el), '.dataflow-lane:nth-child(2) article.dataflow-chip');
        (writeButton as TestEl).click();
        expect(lastPatch).to.deep.equal({ output_mapping: { response: 'response' } });
    });
});
