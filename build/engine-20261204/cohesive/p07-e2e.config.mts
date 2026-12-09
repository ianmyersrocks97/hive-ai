import type { E2EConfig } from 'e2e';
import { web } from '@e2e-dev/web';
export default {
  projectId: 'hive-p07-staged-review',
  targets: [{name:'local-review', engine:web({viewport:{width:960,height:900}}),app:{url:'http://127.0.0.1:27107'}}],
  tests: ['p07-viewer.e2e.ts'],workers:1,retries:0,timeout:45000,
  output:'p07-e2e-placeholder',trace:'on',
} satisfies E2EConfig;
