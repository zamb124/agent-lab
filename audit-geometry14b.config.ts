import config from './web-test-runner.config.ts';
import touch from './web-test-runner.touch.config.ts';
import { readFileSync, appendFileSync } from 'node:fs';
const path = process.env.t;
const probe = readFileSync(path+'/probe14.js','utf8');
export default {
 ...(process.env.AUDIT_TOUCH ? touch : config),
 testRunnerHtml: (src:string) => '<!DOCTYPE html><html><head><script>'+probe+'</script></head><body><script type="module" src="'+src+'"></script></body></html>',
 filterBrowserLogs(log:{args:unknown[]}) {
   const s=log.args[0];
   if(typeof s==='string' && s.startsWith('AUD14:')) {
     appendFileSync(path+'/'+(process.env.AUDIT_TOUCH?'aftertouch14':'after14'),s.slice(6)+'\n');
     return false;
   }
   return config.filterBrowserLogs(log);
 }
};
