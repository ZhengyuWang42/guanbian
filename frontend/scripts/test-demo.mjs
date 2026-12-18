import assert from 'node:assert/strict';
import { chromium } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { join } from 'node:path';
import { createHash } from 'node:crypto';

const dir = fileURLToPath(new URL('../demo-dist/', import.meta.url));
const manifest = JSON.parse(readFileSync(join(dir,'manifest.json')));
assert.equal(manifest.state, 'simulation');
for (const [path, meta] of Object.entries(manifest.files)) {
    const data = readFileSync(join(dir,path));
    assert.equal(data.length, meta.bytes);
    assert.equal(createHash('sha256').update(data).digest('hex'), meta.sha256);
}
const browser = await chromium.launch();
try {
    const page = await browser.newPage();
    page.setDefaultTimeout(5000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    let corrupt = false;
    const origin = 'http://127.0.0.1:8234';
    await page.route('**/*', route => {
        const url = new URL(route.request().url());
        if (url.origin !== origin) { errors.push(url.origin); return route.abort(); }
        const path = url.pathname.slice(1) || 'index.html';
        const body = readFileSync(join(dir,path));
        if (corrupt && path === manifest.shards.start) body[0] ^= 1;
        return route.fulfill({body, contentType: ({
            html:'text/html; charset=utf-8', js:'text/javascript', css:'text/css', json:'application/json',
        })[path.split('.').pop()] ?? 'application/octet-stream'});
    });
    try {
        await page.goto(origin);
        await page.locator('[data-testid=simple-overview]').waitFor();
        await page.getByText('浏览潮声实验时间轴').click();
        await page.locator('.time-plot svg').first().waitFor();
        const chart = page.getByTestId('history-chart');
        await chart.locator('text').filter({hasText:'潮灯模型'}).first().waitFor();
        const windowText = page.getByTestId('zoom-window');
        const full = await windowText.innerText();
        await chart.hover();
        await page.keyboard.down('Control');
        for (let i = 0; i < 12; i++) await page.mouse.wheel(0,-120);
        await page.keyboard.up('Control');
        await page.waitForFunction(text => document.querySelector('[data-testid=zoom-window]').innerText !== text, full);
        await page.getByText('完整视窗', {exact:true}).click();
        await page.waitForFunction(text => document.querySelector('[data-testid=zoom-window]').innerText === text, full);
        await page.getByText('查看模拟资料').click();
        await page.locator('input[name=q]').fill('发布实验记录');
        const type = page.locator('select[name=knowledge_type]');
        if (await type.count()) await type.selectOption('sources');
        await page.locator('button.source-submit').click();
        await page.waitForURL(url => url.hash.includes('q='));
        await page.getByText('模拟记录 · 潮灯模型发布实验记录',{exact:true}).waitFor();
        await page.getByText('模拟记录 · 听潮笔记开放试用',{exact:true}).waitFor({state:'hidden'});
        await page.getByText('模拟记录 · 潮灯模型发布实验记录',{exact:true}).click();
        await page.getByText('历史 · 潮灯模型发布实验记录').click();
        await page.getByText('研究者公开了潮灯', {exact:false}).first().waitFor();
        await page.setViewportSize({width:390,height:844});
        await page.reload();
        await page.getByText('研究者公开了潮灯', {exact:false}).first().waitFor();
        assert.deepEqual(errors, []);
        corrupt = true;
        await page.reload();
        await page.getByText(/文件摘要不一致/).first().waitFor();
        assert.equal(await page.locator('[data-testid=simple-overview]').count(),0);
        console.log('PASS demo hashes, chart, sources, detail, mobile and corrupted shard rejection');
    } catch (error) {
        console.error(errors,(await page.locator('body').innerText()).slice(0,500));
        throw error;
    }
} finally {
    await browser.close();
}
