// The controller owns one browser per incompatible launch profile. Each Python
// worker connects independently. Closing its connection only closes its contexts.
const [, , driver, profile] = process.argv;

async function launch(profile) {
  const {chromium, webkit} = require(driver);
  const options = {host: '127.0.0.1', timeout: 120_000};
  if (profile === 'webkit') return webkit.launchServer(options);
  // Tenant origins always target the local gateway, including offline runs.
  const args = ['--host-resolver-rules=MAP *.lvh.me 127.0.0.1, MAP lvh.me 127.0.0.1'];
  if (profile === 'chromium') {
    args.push(
      '--use-fake-device-for-media-stream',
      '--use-fake-ui-for-media-stream',
      // Avoid CVDisplayLink exhaustion during long screenshot runs on macOS.
      '--disable-features=CDPScreenshotNewSurface',
    );
  } else if (profile !== 'chromium-no-media') {
    throw new Error('Unknown browser profile');
  }
  return chromium.launchServer({...options, channel: 'chromium', args});
}

launch(profile).then(browser => {
  console.log(browser.wsEndpoint());
  // Parent stdin also closes if pytest is interrupted or the coordinator dies.
  process.stdin.on('end', () => browser.close());
  process.stdin.resume();
});
