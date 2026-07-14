import { proxyActivities } from '@temporalio/workflow';
import type * as activities from './activities/index.js';

const { fetchLiveNews, generateInsights, sendWebhookReport } = proxyActivities<typeof activities>({ startToCloseTimeout: '1 minute' });

export async function TestGeneratorWorkflowMagicPipeline(): Promise<string> {
  console.log('Initiating distributed magic workflow...');
  const data = await fetchLiveNews();
  const insights = await generateInsights(data);
  await sendWebhookReport(insights);
  return 'Workflow executed successfully with tangible outputs.';
}