// Run against a disposable backend with local Chrome and Playwright.
const {chromium} = require('playwright');
const {spawn, execFileSync} = require('node:child_process');
const {mkdtempSync, rmSync, mkdirSync, readFileSync} = require('node:fs');
const {join, resolve} = require('node:path');
const {tmpdir} = require('node:os');
const {once} = require('node:events');
const {strict: assert} = require('node:assert');

const root = resolve(__dirname, '..');
const app = process.env.SHIYING_APP ? resolve(process.env.SHIYING_APP) : root;
const tmp = mkdtempSync(join(tmpdir(), 'shiying-check-'));
const out = join(root, 'build', 'screens');
mkdirSync(out, {recursive: true});
const engine = spawn(process.env.PYTHON || 'python3', ['-B', 'server.py', '--desktop',
  '--data-dir', join(tmp, 'preferences'), '--downloads', join(tmp, 'Downloads', '拾影')],
  {cwd: app, stdio: ['pipe', 'pipe', 'inherit']});
const errors = [];
let browser;
async function main() {
  const [first] = await Promise.race([
    once(engine.stdout, 'data'),
    once(engine, 'exit').then(() => {throw Error('server initialization failed');})
  ]);
  const url = first.toString().trim();
  assert.match(url, /^http:\/\/127\.0\.0\.1:\d+$/);
  browser = await chromium.launch({
    executablePath: process.env.CHROME || (process.platform === 'darwin'
      ? '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' : undefined),
    headless: true
  });
  const page = await browser.newPage({viewport: {width: 1280, height: 900}});
  page.setDefaultTimeout(8000);
  page.on('pageerror', e => errors.push(e.message));
  await page.route('**/*', route => route.request().url().startsWith(url + '/') ? route.continue() : route.abort());
  await page.goto(url);
  await page.waitForSelector('#engine-state.online');
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({path: join(out, 'desktop.png'), fullPage: true});
  assert.equal(await page.inputValue('#parallelism'), '50');
  assert.equal(await page.inputValue('#connections'), '16');
  if (process.argv.includes('--open-media')) {
    // No stubbed backend or media responses. The desktop service downloads
    // MDN's CC0 silent flower clip to temporary storage, from a real UI click.
    page.setDefaultTimeout(55000);
    await page.fill('#links', 'https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4');
    await page.click('#parse-button');
    await page.waitForSelector('.badge.ready, .badge.failed');
    assert(await page.isVisible('.badge.ready'), await page.locator('.row-main').first().innerText());
    await page.click('[data-action=output]');
    await page.selectOption('#output-format', 'compatible');
    await page.click('#download-selected');
    await page.waitForSelector('.badge.completed, .badge.failed');
    assert(await page.isVisible('.badge.completed'), await page.locator('.row-main').first().innerText());
    await page.reload();
    await page.waitForSelector('#engine-state.online');
    await page.click('[data-view=history]');
    await page.click('[data-action=play]');
    await page.waitForFunction(() => document.querySelector('#player').readyState >= 2);
    const [width, height] = await page.evaluate(() => {
      const media = document.querySelector('#player');
      media.pause();
      media.currentTime = media.duration / 2;
      return [media.videoWidth, media.videoHeight];
    });
    assert.deepEqual([width, height], [960, 540]);
    await page.waitForFunction(() => {
      const v = document.querySelector('#player');
      return !v.seeking && v.currentTime > 0 && v.readyState >= 2;
    });
    await page.keyboard.press('Escape');
    await page.click('#clear-history');
    await page.click('#confirm-clear');
    await page.waitForSelector('.job', {state:'detached'});
    assert.deepEqual(errors, []);
    console.log('Live UI OK. Parse, H.264 download, reload, history, playback, seek and clear. Video 960 x 540.');
    return;
  }
  await page.click('#submit-button');
  assert.match(await page.textContent('#form-error'), /请先/);
  await page.click('#settings-button');
  await page.fill('#proxy', 'http://proxy.invalid');
  await page.click('#save-network');
  await page.waitForSelector('#network-error:visible');
  await page.setInputFiles('#cookie-file', {name: 'cookies.txt', mimeType: 'text/plain',
    buffer: Buffer.from('# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\texample_cookie\tUI_TEST_ONLY\n')});
  await page.waitForSelector('#cookie-clear:visible');
  assert.match(await page.textContent('#session-status'), /YouTube/);
  await page.click('#cookie-clear');
  await page.waitForSelector('#cookie-clear', {state: 'hidden'});
  await page.fill('#proxy', '');
  await page.click('#save-network');
  await page.waitForSelector('#settings-dialog', {state: 'hidden'});
  await page.click('#sites-button');
  await page.waitForSelector('#sites-dialog:visible');
  await page.fill('#site-search', 'B站');
  await page.waitForFunction(() => document.querySelector('#site-results').textContent.includes('BiliBili'));
  await page.keyboard.press('Escape');
  await page.click('#help-button');
  await page.waitForSelector('#help-dialog:visible');
  await page.keyboard.press('Escape');
  await page.click('#edit-folder');
  await page.fill('#directory', 'invalid path');
  await page.click('#save-directory');
  await page.waitForSelector('#directory-error:visible');
  await page.fill('#directory', tmp);
  await page.click('#save-directory');
  await page.waitForSelector('#folder-dialog', {state:'hidden'});
  await page.click('#edit-folder');
  await page.click('#reset-directory');
  await page.click('#save-directory');
  await page.waitForSelector('#folder-dialog', {state:'hidden'});
  await page.click('label:has(input[value=audio])');
  assert(await page.isVisible('#audio-description'));
  await page.selectOption('#connections', '4');
  await page.selectOption('#parallelism', '8');
  await page.waitForFunction(() => document.querySelector('#concurrency').textContent.includes(' / 8'));
  await page.reload();
  await page.waitForSelector('#engine-state.online');
  assert(await page.isVisible('#audio-description'));
  assert.equal(await page.inputValue('#connections'), '4');
  assert.equal(await page.inputValue('#parallelism'), '8');
  await page.click('label:has(input[value=video])');
  await page.click('#max-speed');
  await page.waitForFunction(() => document.querySelector('#concurrency').textContent.includes(' / 50'));
  assert.equal(await page.inputValue('#connections'), '16');
  await page.setInputFiles('#import-file', {name: 'list.txt', mimeType: 'text/plain',
    buffer: Buffer.from('视频 https://v.douyin.com/sample/ ，youtu.be/example\n标题 https://www.xiaohongshu.com/discovery/item/0123456789abcdef?xsec_token=TEST_ONLY=&xsec_source=pc_share')});
  await page.waitForFunction(() => document.querySelector('#link-count').textContent === '3 / 50');
  const input = await page.inputValue('#links');
  await page.route('**/api/batch', async r => {
    const body = r.request().postDataJSON();
    assert.equal(input, body.text);
    assert.equal(body.options.connections, 16);
    assert(body.parse_only);
    await r.fulfill({json: {ids: ['dummy1', 'dummy2', 'dummy3'], skipped: 0}});
  });
  await page.click('#parse-button');
  await page.waitForFunction(() => !document.querySelector('#links').value);
  await page.click('[data-view=history]');
  assert(!await page.isVisible('#composer'));
  await page.click('[data-view=queue]');
  for (const w of [1440, 1100, 1024, 900, 834, 768, 736, 735, 540, 430, 390, 375, 320]) {
    await page.setViewportSize({width: w, height: 900});
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth);
    assert(!overflow, 'viewport overflow at ' + w);
    if ([390, 900].includes(w)) await page.screenshot({path: join(out, 'layout-' + w + '.png'), fullPage: true, animations: 'disabled'});
  }
  const data = ['downloading', 'ready', 'completed', 'failed', 'cancelled', 'analyzing', 'processing', 'queued', 'paused']
    .map((status, i) => ({
      id: 'test' + i, created_at: 1712345600, updated_at: 1712345600, status,
      title: i === 3 ? '<img onerror=alert("bad")>' : '本机合成测试 · 绿色山谷与光影 0' + (i + 1),
      source: '示例站点', duration: 45, speed: i === 0 ? 10485760 : 0,
      total: 19496889, downloaded: 8388608, progress: i === 0 ? 42.6 : 0, eta: 1,
      transport: i === 0 ? 'HTTP Range' : '', lanes: 16, options: {mode: 'video', container: 'mp4', quality: '1080'},
      qualities: [2160, 1080, 720, 360],
      error: i === 3 ? '测试失败信息' : null, detail: i === 3 ? 'error> <script>fail</script>' : null,
      file_available: i === 2
    }));
  await page.route('**/api/jobs', r => r.fulfill({json: {jobs: data, concurrency: 50}}));
  await page.evaluate(() => refresh());
  await page.waitForSelector('.job');
  assert.equal(await page.locator('.job').count(), 9);
  assert(await page.isVisible('#resume-all'));
  assert(await page.isVisible('#pause-all'));
  await page.click('[data-filter=paused]');
  assert.equal(await page.locator('.job').count(), 1);
  await page.click('[data-filter=all]');
  assert.equal(await page.locator('.job img, .job script').count(), 0);
  assert.equal(await page.textContent('#speed'), '10.0 MB/s');
  let requestedOutput;
  await page.route('**/api/action', r => {
    requestedOutput = r.request().postDataJSON();
    return r.fulfill({json: {ok: true}});
  });
  await page.click('[data-action=output]');
  await page.waitForSelector('#output-dialog:visible');
  assert.equal(await page.inputValue('#output-quality'), '1080');
  assert.deepEqual(await page.locator('#output-quality option').evaluateAll(rows => rows.map(r => r.value)),
    ['best', '2160', '1080', '720', '360']);
  await page.selectOption('#output-format', 'mp3');
  assert(!await page.isVisible('#output-quality'));
  await page.selectOption('#output-format', 'compatible');
  await page.selectOption('#output-quality', '360');
  assert.match(await page.textContent('#output-explain'), /H\.264/);
  assert(await page.evaluate(() => document.querySelector('#output-dialog').scrollWidth <=
    document.querySelector('#output-dialog').clientWidth), 'output dialog overflow');
  await page.setViewportSize({width: 1280, height: 900});
  await page.screenshot({path: join(out, 'output.png'), fullPage: false});
  await page.click('#download-selected');
  await page.waitForSelector('#output-dialog', {state: 'hidden'});
  assert.deepEqual(requestedOutput, {id:'test1', action:'download',
    output:{mode:'video', container:'compatible', quality:'360'}});
  assert.equal(await page.inputValue('#container'), 'mp4');
  assert.equal(await page.inputValue('#quality'), '1080');
  for (const w of [320, 390, 768, 1080, 1280]) {
    await page.setViewportSize({width: w, height: 900});
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'row overflow at ' + w);
    if (w === 390 || w === 1280) await page.screenshot({path: join(out, 'jobs-' + w + '.png'), fullPage: true});
  }
  await page.click('[data-filter=active]');
  assert.equal(await page.locator('.job').count(), 4);
  await page.click('#cancel-all');
  await page.waitForSelector('#stop-dialog:visible');
  await page.keyboard.press('Escape');
  await page.click('[data-view=history]');
  assert.equal(await page.locator('.job').count(), 3);
  await page.fill('#queue-search', '绿色');
  assert.equal(await page.locator('.job').count(), 2);
  assert(!await page.isVisible('#clear-history'));
  await page.fill('#queue-search', '没有此视频');
  assert.equal(await page.locator('.job').count(), 0);
  await page.fill('#queue-search', '');
  const ff = execFileSync(process.env.PYTHON || 'python3', ['-B', '-c',
    'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())'], {encoding:'utf8'}).trim();
  const clip = join(tmp, 'preview.mp4');
  execFileSync(ff, ['-nostdin', '-loglevel', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=160x90:rate=10',
    '-t', '4', '-c:v', 'libx264', '-movflags', '+faststart', '-y', clip]);
  await page.route('**/media/test2', r => r.fulfill({path:clip, contentType:'video/mp4'}));
  await page.click('[data-action=play]');
  await page.waitForFunction(() => document.querySelector('#player').readyState >= 2);
  assert.equal(await page.evaluate(() => document.querySelector('#player').videoWidth), 160);
  await page.keyboard.press('Escape');
  await page.waitForFunction(() => !document.querySelector('#player').hasAttribute('src'));
  await page.click('#clear-history');
  await page.waitForSelector('#clear-dialog:visible');
  await page.keyboard.press('Escape');
  assert(!readFileSync(join(tmp, 'preferences', 'settings.json'), 'utf8').includes('UI_TEST_ONLY'));
  assert.deepEqual(errors, []);
  console.log('UI OK. 13 viewport widths, settings, local session, text import, parsing, per-item output, live rows, filters, dialogs, playback, history.');
}
main().catch(e => { console.error(e); process.exitCode = 1; }).finally(async () => {
  if (browser) await browser.close();
  if (engine.exitCode === null) { engine.stdin.end(); await once(engine, 'exit'); }
  rmSync(tmp, {recursive:true, force:true});
});
