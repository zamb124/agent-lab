import pytest
from tests.ui.e2e.ui_gallery import OUT, APEX, VIEWPORTS, capture_screen, capture_page
from tests.ui.e2e.test_ui_audit_screenshots import ROUTES

pytestmark = [pytest.mark.asyncio, pytest.mark.e2e, pytest.mark.timeout(140)]
CASES = { 'frontend':'dashboard', 'networkle':'networkle/tasks','worktracker':'worktracker/my','flows':'flows/skills','rag':'rag/search','office':'documents','shop':'shop','geo':'geo/sources','stock':'stock/products','sync':'sync','wiki':'wiki' }

@pytest.mark.parametrize('service', list(CASES))
@pytest.mark.usefixtures("flows_ui")
async def test_switcher(ui_page_system, service):
    page = ui_page_system
    svc, url, shell = next(r for r in ROUTES if r[0]==service and r[1].rstrip('/').endswith('/'+CASES[service]))
    await page.set_viewport_size(VIEWPORTS['desktop'])
    await capture_page(page, svc, url, shell, 'wide')
    logo = page.locator('.sidebar-logo-hit:visible').first
    await logo.locator('img').evaluate('img=>img.decode()')
    await capture_screen(page, OUT/'shell'/f'{service}-wide.png')
    await logo.click()
    chooser=page.locator('platform-services-modal platform-services-launcher')
    await chooser.locator('.tile').first.wait_for()
    await capture_screen(page, OUT/'shell'/f'{service}-catalog.png')
    if service=='frontend':
        for name,w,h in [('tablet',820,1024),('phone',390,844),('narrow',320,640)]:
            await page.set_viewport_size({'width':w,'height':h})
            await capture_screen(page, OUT/'shell'/f'{service}-catalog-{name}.png')
    await page.keyboard.press('Escape')
    await chooser.wait_for(state='hidden')
    await page.set_viewport_size(VIEWPORTS['tablet'])
    await capture_screen(page, OUT/'shell'/f'{service}-tablet.png')
    await page.set_viewport_size(VIEWPORTS['desktop'])
    await page.evaluate("document.documentElement.setAttribute('data-theme','dark');document.documentElement.removeAttribute('data-platform-theme-lock')")
    await capture_screen(page, OUT/'shell'/f'{service}-dark.png')
    if service=='frontend':
        await logo.click()
        await chooser.locator('.tile').first.wait_for()
        await capture_screen(page, OUT/'shell'/f'{service}-catalog-dark.png')
        await page.keyboard.press('Escape')
        await chooser.wait_for(state='hidden')
        await page.set_viewport_size(VIEWPORTS['mobile'])
        await capture_screen(page, OUT/'shell'/f'{service}-mobile-dark.png')
        await page.evaluate("document.documentElement.setAttribute('data-theme','light')")
        await capture_screen(page, OUT/'shell'/f'{service}-mobile.png')

async def test_public(ui_page_anonymous):
    p=ui_page_anonymous
    await p.set_viewport_size(dict(width=1440,height=1024))
    await p.goto(APEX+'/', wait_until='networkidle')
    await p.locator('[aria-controls=landing-products-menu]').first.click()
    await p.locator('#landing-products-menu .product-nav-card').first.wait_for()
    await p.locator('#landing-products-menu img').evaluate_all("imgs => Promise.all(imgs.map(el => el.decode()))")
    await capture_screen(p, OUT/'shell'/'landing-products.png')
