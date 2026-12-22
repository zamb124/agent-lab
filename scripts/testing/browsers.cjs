// The controller owns one browser per incompatible launch profile. Each Python
// worker connects independently. Closing its connection only closes its contexts.
const [, , driver, profile] = process.argv;

async function launch(profile) {
  const {chromium, webkit} = require(driver);
  const options = {host: '127.0.0.1', timeout: 120_000};
  if (profile === 'webkit') return webkit.launchServer(options);
  if (profile === 'chromium-no-media') return chromium.launchServer({...options, channel: 'chromium'});
  if (profile !== 'chromium') throw new Error('Unknown browser profile');
  return chromium.launchServer({...options, channel: 'chromium', args: [
    '--use-fake-device-for-media-stream',
    '--use-fake-ui-for-media-stream',
    // Avoid CVDisplayLink exhaustion during long screenshot runs on macOS.
    '--disable-features=CDPScreenshotNewSurface',
  ]});
}

launch(profile).then(browser => {
  console.log(browser.wsEndpoint());
  // Parent stdin also closes if pytest is interrupted or the coordinator dies.
  process.stdin.on('end', () => browser.close());
  process.stdin.resume();
});
