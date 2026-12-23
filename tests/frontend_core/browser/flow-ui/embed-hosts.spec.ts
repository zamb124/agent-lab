import { render } from 'lit';
import { PlatformFlowUI } from '@platform/lib/flow-ui/components/platform-flow-ui.js';
import { FlowUIDrawer } from '@platform/lib/flow-ui/shell/drawer.js';
import { FlowUIPageHost } from '@platform/lib/flow-ui/shell/page-host.js';
import { expect } from '../helpers/render.js';

describe('Flow UI embed hosts', () => {
    for (const display of ['page', 'drawer']) {
        it(`forwards the public chat contract in ${display} mode`, () => {
            const host = display === 'page' ? new FlowUIPageHost() : new FlowUIDrawer();
            const getExtraMetadataVariables = () => ({ case: display });
            const getRequestHeaders = () => ({});
            const config = {
                baseUrl: 'https://flows.example',
                platformUiOrigin: ' https://ui.example/// ',
                voiceBaseUrl: 'https://voice.example',
                companyId: 'company',
                assistantTitle: 'Assistant',
                getExtraMetadataVariables,
                getRequestHeaders,
            };
            host.config = config;
            // Render detached so the chat never starts a network session.
            const container = document.createElement('div');
            render(host.render(), container);
            const chat = container.querySelector('platform-flow-ui');
            if (!(chat instanceof PlatformFlowUI)) throw new Error('Missing Flow UI chat');
            expect(chat.display).to.equal(display);
            expect(chat.profile).to.equal('embed_public');
            expect(chat.credentials).to.equal('include');
            expect(chat.getAttribute('company-id')).to.equal(config.companyId);
            expect(chat.getAttribute('assistant-title')).to.equal(config.assistantTitle);
            expect(chat.getAttribute('voice-base-url')).to.equal(config.voiceBaseUrl);
            expect(chat.getAttribute('platform-ui-origin')).to.equal('https://ui.example');
            expect(host.getAttribute('platform-ui-origin')).to.equal('https://ui.example');
            expect(chat.getRequestHeaders).to.equal(getRequestHeaders);
            expect(chat.getExtraMetadataVariables).to.equal(getExtraMetadataVariables);

            host.config = { ...config, credentials: 'omit', platformUiOrigin: '' };
            if (host instanceof FlowUIDrawer) host.expanded = true;
            render(host.render(), container);
            expect(container.querySelector('platform-flow-ui')).to.equal(chat);
            expect(chat.credentials).to.equal('omit');
            expect(chat.drawerExpanded).to.equal(display === 'drawer');
            expect(host.hasAttribute('platform-ui-origin')).to.equal(false);
        });
    }
});
