import browserSuite, { launchUiBrowser } from './web-test-runner.config.ts';

export default {
    ...browserSuite,
    files: ['tests/frontend_core/touch/**/*.spec.ts'],
    browsers: [launchUiBrowser('chromium', 2), launchUiBrowser('webkit', 3)],
};
