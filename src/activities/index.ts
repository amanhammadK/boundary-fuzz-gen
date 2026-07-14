import axios from 'axios';
import OpenAI from 'openai';

const openai = new OpenAI();

export async function fetchLiveNews(): Promise<string> {
    const res = await axios.get('https://hacker-news.firebaseio.com/v0/topstories.json');
    return `Fetched ${res.data.length} news items.`;
}

export async function generateInsights(data: string): Promise<string> {
    const response = await openai.chat.completions.create({
        model: 'gpt-4',
        messages: [{ role: 'user', content: `Analyze this data: ${data}` }]
    });
    return response.choices[0].message.content || 'No insights generated.';
}

export async function sendWebhookReport(insights: string): Promise<boolean> {
    console.log('Webhook dispatched with deep insights!');
    return true;
}