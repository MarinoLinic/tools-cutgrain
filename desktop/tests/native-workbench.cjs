
'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const exec = require('node:util').promisify(require('node:child_process').execFile);
const {startNative, quitNative} = require('./native-harness.cjs');

async function makeSources(folder) {
  const sources = ['Harbor.mp4', 'Headland.mp4', 'Spare shot.mp4'].map(name => path.join(folder, name));
  for (const [index, source] of sources.entries()) {
    await exec('ffmpeg', ['-hide_banner', '-v', 'error', '-nostdin', '-n', '-f', 'lavfi',
      '-i', (index ? 'smptebars' : 'testsrc2') + '=s=320x180:r=30:d=5', '-f', 'lavfi',
      '-i', 'sine=frequency=' + (index ? 660 : 440) + ':sample_rate=48000:duration=5',
      '-shortest', '-c:v', 'libx264', '-threads', '1', '-pix_fmt', 'yuv420p',
      '-c:a', 'aac', source], {windowsHide: true, timeout: 15_000});
  }
  return sources;
}

async function nativeWorkbench(exe, scratch) {
  await fs.mkdir(scratch, {recursive: true});
  const sources = await makeSources(scratch);
  const originalSources = await Promise.all(sources.map(source => fs.readFile(source)));
  const native = await startNative(exe, path.join(scratch, 'runtime'));
  const {page} = native;
  const pageErrors = [], checks = [];
  page.on('pageerror', error => pageErrors.push(error.message));
  const locator = id => page.locator('#' + id);
  const row = name => page.getByRole('button', {name: 'Open in Source: ' + name});
  const wait = predicate => page.waitForFunction(predicate, null, {timeout: 10_000});
  const setTime = async (id, value) => {
    await locator(id).fill(value);
    await locator(id).blur();
  };
  const seek = frame => page.evaluate(position => window.CutgrainWorkbench.seek(position), frame);
  const clipTimes = () => page.evaluate(() => project().clips.map(clip =>
    [clip.start, clip.duration, clip.transition.type]));
  const timelineClips = page.locator('#timeline-track .timeline-clip');
  const screenshot = name => page.screenshot({path: path.join(scratch, name), animations: 'disabled'});

  let primaryClosed = false;
  try {
    await wait(() => window.CutgrainWorkbench && typeof config === 'object');
    await page.setViewportSize({width: 1360, height: 820});
    await locator('cg-paste-media').click();
    await locator('dialog-paths').fill(sources.join('\n'));
    await locator('dialog-submit').click();
    await locator('path-dialog').waitFor({state: 'hidden'});
    await wait(() => $('cg-bin-list').children.length === 3 && $('cg-source-video').readyState >= 2);
    assert.deepEqual(await clipTimes(), []);
    assert.equal(await locator('cg-source-out-value').inputValue(), '5');

    const ruler = locator('cg-source-seek');
    await ruler.press('Home');
    for (let frame = 0; frame < 12; frame++) await ruler.press('ArrowRight');
    await ruler.press('i');
    assert.equal(await locator('cg-source-in-value').inputValue(), '0.4');
    await setTime('cg-source-out-value', '2.4');
    await locator('cg-append').click();
    await wait(() => clips.length === 1);
    await row('Headland.mp4').click();
    await setTime('cg-source-out-value', '2');
    await locator('cg-append').click();
    await wait(() => clips.length === 2);
    assert.deepEqual(await clipTimes(), [[0.4, 2, 'cut'], [0, 2, 'cut']]);
    checks.push('Import stays in Project media; marked Source ranges add as hard cuts');

    await seek(54);
    await locator('cg-program-forward').click();
    assert.equal(await locator('desktop-timeline-seek').inputValue(), '55');
    await locator('cg-program-play').click();
    await wait(() => selected === 1 && Number($('desktop-timeline-seek').value) >= 66 && !$('player').paused);
    await locator('cg-program-play').click();
    assert.ok(await page.evaluate(() => $('player').paused && $('cg-source-video').paused));
    checks.push('Program steps and plays across the cut independently of Source');

    await seek(30);
    await locator('cg-split').click();
    await wait(() => clips.length === 3);
    assert.equal(await page.evaluate(() => clipFrames(total())), 120);
    assert.deepEqual(await clipTimes(), [[0.4, 1, 'cut'], [1.4, 1, 'cut'], [0, 2, 'cut']]);
    await locator('cg-undo').click();
    await wait(() => clips.length === 2);
    await locator('cg-redo').click();
    await wait(() => clips.length === 3);
    await locator('cg-undo').click();
    await wait(() => clips.length === 2);
    await timelineClips.first().click();
    await locator('cg-move-later').click();
    await wait(() => $('timeline-track').firstElementChild.dataset.layoutStart === '0' &&
      $('timeline-track').lastElementChild.dataset.layoutStart === '60');
    assert.deepEqual(await clipTimes(), [[0, 2, 'cut'], [0.4, 2, 'cut']]);
    const [left, right] = await Promise.all([timelineClips.first().boundingBox(), timelineClips.last().boundingBox()]);
    assert.ok(left.x < right.x);
    await locator('cg-undo').click();
    await wait(() => clips[0].name === 'Harbor.mp4');
    checks.push('Split preserves frames and source continuity; equal-duration reorder and Undo/Redo work');

    await row('Headland.mp4').dragTo(locator('timeline-track'), {targetPosition: {x: 12, y: 15}});
    await wait(() => clips.length === 3);
    assert.deepEqual(await clipTimes(), [[0, 2, 'cut'], [0.4, 2, 'cut'], [0, 2, 'cut']]);
    await locator('cg-undo').click();
    await wait(() => clips.length === 2);
    await seek(45);
    await locator('cg-trim').click();
    await locator('cg-trim-out').click();
    await wait(() => clips[0].duration === 1.5);
    assert.deepEqual(await clipTimes(), [[0.4, 1.5, 'cut'], [0, 2, 'cut']]);
    await screenshot('workbench-edit.png');
    checks.push('Native drag from Project media inserts, and Trim end uses the timeline playhead');

    await locator('preview-button').click();
    await page.waitForFunction(() => $('player').dataset.rendered === 'true' && $('player').readyState >= 2,
      null, {timeout: 45_000});
    assert.equal(await page.evaluate(() => $('player').controls), false);
    await locator('cg-activity-toggle').waitFor();
    await locator('cg-activity').waitFor({state: 'hidden', timeout: 8500});
    await locator('cg-activity-toggle').click();
    await locator('cg-activity').waitFor();
    await locator('cg-hide-activity').click();
    await locator('cg-activity').waitFor({state: 'hidden'});
    await locator('cg-tab-review').click();
    await page.setViewportSize({width: 1024, height: 690});
    const layout = await page.evaluate(() => ({
      width: document.documentElement.scrollWidth,
      viewport: innerWidth,
      timeline: document.querySelector('.timeline').getBoundingClientRect().bottom,
      height: innerHeight
    }));
    assert.ok(layout.width <= layout.viewport && layout.timeline <= layout.height);
    checks.push('Rendered Program keeps custom transport; Activity and compact Review remain accessible');

    await row('Spare shot.mp4').click();
    await setTime('cg-source-in-value', '0.5');
    await setTime('cg-source-out-value', '1.5');
    await locator('save-project').click();
    await locator('dialog-paths').fill(path.join(scratch, 'Portable edit'));
    await locator('dialog-submit').click();
    await locator('path-dialog').waitFor({state: 'hidden'});
    const saved = JSON.parse(await fs.readFile(path.join(scratch, 'Portable edit', 'project.json'), 'utf8'));
    assert.equal(saved.clips[0].start, 0.4);
    assert.equal(saved.clips[0].duration, 1.5);
    await page.setViewportSize({width: 1360, height: 820});
    await locator('cg-open-export').click();
    await setTime('export-folder', scratch);
    await setTime('export-name', 'verified-cut.mp4');
    await locator('export-button').click();
    await page.waitForFunction(() => !currentJob && $('job-message').textContent.includes('verified-cut.mp4')
      && $('job-result').textContent.includes('Download'), null, {timeout: 45_000});
    const exportPath = path.join(scratch, 'verified-cut.mp4');
    const probe = JSON.parse((await exec('ffprobe', ['-v', 'error', '-count_frames', '-show_entries',
      'stream=codec_type,nb_read_frames:format=duration', '-of', 'json', exportPath],
    {windowsHide: true, timeout: 15_000})).stdout);
    assert.equal(Number(probe.format.duration), 3.5);
    assert.equal(Number(probe.streams.find(stream => stream.codec_type === 'video').nb_read_frames), 105);
    assert.ok(Number(probe.streams.find(stream => stream.codec_type === 'audio').nb_read_frames) > 100);
    assert.deepEqual(await Promise.all(sources.map(source => fs.readFile(source))), originalSources);
    assert.deepEqual(pageErrors, []);
    checks.push('Portable reopen retains the edit; export decodes with audio and source bytes intact');

    await quitNative(native);
    primaryClosed = true;
    const reopened = await startNative(exe, path.join(scratch, 'runtime'), path.join(scratch, 'Portable edit', 'project.json'));
    try {
      const spare = reopened.page.getByRole('button', {name: 'Open in Source: Spare shot.mp4'});
      await spare.waitFor({timeout: 15_000});
      await spare.click();
      assert.equal(await reopened.page.locator('#cg-source-in-value').inputValue(), '0.5');
      assert.equal(await reopened.page.locator('#cg-source-out-value').inputValue(), '1.5');
      assert.equal(await reopened.page.evaluate(() => clips.length), 2);
      await reopened.page.locator('#timeline-track .timeline-clip').first().click();
      await reopened.page.locator('#cg-delete').click();
      await reopened.page.waitForFunction(() => clips.length === 1);
      const retained = reopened.page.getByRole('button', {name: 'Open in Source: Harbor.mp4'});
      await retained.click();
      assert.equal(await reopened.page.locator('#cg-source-name').textContent(), 'Harbor.mp4');
      await reopened.page.locator('#cg-undo').click();
      await reopened.page.waitForFunction(() => clips.length === 2);
    } finally { await quitNative(reopened); }
    checks.push('The private bin survives restart and removing a clip retains its source in Project media');
    await fs.writeFile(path.join(scratch, 'native-workbench.json'), JSON.stringify({checks, probe}, null, 2));
    console.log(JSON.stringify({checks, probe}));
  } catch (error) {
    await screenshot('failure.png').catch(() => {});
    await fs.writeFile(path.join(scratch, 'failure.json'), JSON.stringify({
      failure: error.message, pageErrors, checks
    }, null, 2));
    throw error;
  } finally {
    if (!primaryClosed) await quitNative(native);
  }
}

const [exe, scratch] = process.argv.slice(2);
if (!exe || !scratch) throw new Error('Usage: node desktop/tests/native-workbench.cjs <installed exe> <fresh scratch folder>');
nativeWorkbench(path.resolve(exe), path.resolve(scratch)).catch(error => {
  console.error(String(error).replace(/#[A-Za-z0-9_-]+(?=(?: |$))/g, '#[session]'));
  process.exitCode = 1;
});
