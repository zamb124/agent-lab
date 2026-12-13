import { expect } from '../helpers/render.js';
import { readGraphDraft, writeGraphDraft, clearGraphDraft } from '../../../../apps/flows/ui/_helpers/flow-graph-draft.js';

describe('Agent graph recovery', () => {
    const key = JSON.stringify(['shop', 'owner', 'assistant', 'base']);
    afterEach(() => clearGraphDraft(key));

    it('restores secret variables only from the current server graph', () => {
        const data = { nodes: {}, edges: [], entry: null, variables: {}, resources: {} };
        writeGraphDraft(key, 'v1', { ...data, variables: { protected: { secret: true, value: 'temporary' } } });
        const server = { ...data, variables: { protected: { secret: true, value: 'published' } } };
        expect(readGraphDraft(key, 'v1', server)).to.deep.equal({ status: 'ready', name: '', data: server, excludedSecrets: true });
        expect(readGraphDraft(key, 'v1', data)).to.deep.equal({ status: 'ready', name: '', data, excludedSecrets: true });
    });

    it('keeps only the graph and refuses to overwrite a different version', () => {
        const graph = { nodes: { main: { prompt: 'Ask a question' } }, edges: [], entry: 'main', variables: {}, resources: {} };
        writeGraphDraft(key, 'v1', { ...graph, previewExecutionState: { user: 'sample' } }, 'Доставка');
        expect(readGraphDraft(key, 'v1', graph)).to.deep.equal({ status: 'ready', name: 'Доставка', data: graph, excludedSecrets: false });
        expect(readGraphDraft(key, 'v2', graph).status).to.equal('conflict');
        expect(readGraphDraft(JSON.stringify(['shop', 'owner', 'assistant', 'sales']), 'v1', graph).status).to.equal('missing');
        expect(readGraphDraft(JSON.stringify(['shop', 'guest', 'assistant', 'base']), 'v1', graph).status).to.equal('missing');
        clearGraphDraft(key);
        expect(readGraphDraft(key, 'v1', graph).status).to.equal('missing');
    });
});
