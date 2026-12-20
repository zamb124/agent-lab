import { setViewport } from '@web/test-runner-commands';
import { render } from 'lit';
import { desktopIpc, type McpClient } from '@platform/lib/utils/tauri-desktop-bridge.js';
import { connectionStyles, renderConnections } from '../../../../apps/frontend/ui/companion/mcp-connections.js';
import ru from '../../../../core/i18n/translations/ru/desktop.json' with { type: 'json' };
import en from '../../../../core/i18n/translations/en/desktop.json' with { type: 'json' };
import { ensureTokensLoaded } from '../helpers/dom.js';
import { expect, fixture, html } from '../helpers/render.js';

const clients: McpClient[] = ['Codex', 'Cursor', 'VS Code', 'Kiro', 'Claude Code', 'OpenCode', 'GitHub Copilot', 'LM Studio'];

describe('Linnex Desktop · MCP', function () {
    this.timeout(60_000);
    for (const [theme, messages] of [['light', en], ['dark', ru]] as const) {
        it(`loads all bundled marks and keeps one row in ${theme} mode`, async () => {
            await ensureTokensLoaded();
            document.documentElement.dataset.theme = theme;
            const host = await fixture<HTMLElement>(html`<section></section>`);
            const root = host.attachShadow({ mode: 'open' });
            const style = document.createElement('style');
            style.textContent = connectionStyles.cssText;
            root.append(style);
            function draw(visible: McpClient[], connecting: McpClient | null = null) {
                render(renderConnections({
                    clients: visible, connecting,
                    text: (key, vars) => messages[key].replace('{client}', vars?.client ?? ''),
                    connect: desktopIpc.connectMcp,
                    manage: desktopIpc.manageMcp,
                }), root);
            }
            draw(clients);
            const icons = [...root.querySelectorAll<HTMLImageElement>('[data-mcp-client] img')];
            expect(new Set(icons.map(icon => icon.src)).size).to.equal(clients.length);
            await Promise.all([...root.querySelectorAll('img')].map(icon => icon.decode()));
            await document.fonts.ready;
            for (const width of [320, 360, 361, 406, 431, 441, 461, 541, 611, 621, 661, 741, 761, 781, 831, 881, 901, 921, 941, 1041, 1061, 1081, 1100, 1161, 1280, 1281, 1440]) {
                await setViewport({ width, height: 400 });
                // Include small installations with the longest labels as well as the full bar.
                for (let count = 1; count <= clients.length; count++) {
                    draw(clients.slice(-count));
                    const buttons = [...root.querySelectorAll('button')];
                    expect(buttons.length).to.equal(count + 1);
                    expect(new Set(buttons.map(b => b.offsetTop)).size, [width, count].join("/")).to.equal(1);
                    for (const button of buttons) {
                        expect(button.getAttribute('aria-label')).to.equal(button.title);
                        expect(button.title.length).to.be.greaterThan(0);
                        expect(button.offsetWidth).to.be.at.least(30);
                        expect(button.offsetHeight).to.be.at.least(36);
                        expect(button.getBoundingClientRect().right).to.be.at.most(width);
                    }
                }
            }
            draw(clients, 'Cursor');
            expect(root.querySelector('[aria-busy=true]')?.getAttribute('data-mcp-client')).to.equal('Cursor');
            expect(root.querySelectorAll('button:disabled').length).to.equal(clients.length);
            expect(root.querySelector('[role=status]')?.textContent).to.contain('Cursor');
            draw([]);
            expect(root.querySelectorAll('button').length).to.equal(1);
            expect(root.querySelector('button')?.textContent).to.contain(messages.mcp_other);
            expect(root.querySelector('.prompt')).to.equal(null);
        });
    }
    afterEach(() => { delete document.documentElement.dataset.theme; });
});
