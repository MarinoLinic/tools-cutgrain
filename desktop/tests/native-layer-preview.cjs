'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const exec = require('node:util').promisify(require('node:child_process').execFile);
const {startNative, quitNative} = require('./native-harness.cjs');

async function ffmpeg(args, encoding = 'utf8') {
  return (await exec('ffmpeg', ['-hide_banner', '-nostdin', '-v', 'error', ...args],
    {encoding, windowsHide: true, timeout: 20_000})).stdout;
}

async function fixture(scratch) {
  const base = path.join(scratch, 'Slate.mp4');
  const video = path.join(scratch, 'Color change.mp4');
  const still = path.join(scratch, 'Frame marker.png');
  const color = (value, duration) => ['-f', 'lavfi', '-i',
    'color=c=' + value + ':s=320x180:r=24:d=' + duration];
  const encode = ['-c:v', 'libx264', '-threads', '1', '-pix_fmt', 'yuv420p'];
  await Promise.all([
    ffmpeg(['-n', ...color('0x293f4b', 4), ...encode, base]),
    ffmpeg(['-n', ...color('0xe85d2a', 3), '-f', 'lavfi', '-i',
      'sine=frequency=880:sample_rate=48000:duration=3', '-vf',
      "drawbox=color=0x187ef0:t=fill:enable='gte(t,0.8)'", ...encode, '-c:a', 'aac', video]),
    ffmpeg(['-n', ...color('0x6bfd38', 1), '-frames:v', '1', '-threads', '1', still]),
  ]);
  const manifest = path.join(scratch, 'Picture layer study.json');
  await fs.writeFile(manifest, JSON.stringify({
    version: 1, canvas: {width: 320, height: 180, fps: 24, fit: 'contain'},
    clips: [{path: base, name: 'Slate', start: 0, duration: 4, transition: {type: 'cut'}}],
    overlays: [
      {path: video, name: 'Color change', start: 0.5, end: 3, source_start: 0.25, width: 0.36, x: 0.1, y: 0.14},
      {path: still, name: 'Frame marker', start: 25.2 / 24, end: 26.2 / 24, width: 0.3, x: 0.8, y: 0.72},
    ],
  }), {flag: 'wx'});
  return manifest;
}

async function pixel(screenshot, point) {
  const coordinate = [point.x, point.y].map(Math.floor).join(':');
  return [...await ffmpeg(['-i', screenshot, '-frames:v', '1', '-vf',
    'format=rgb24,crop=1:1:' + coordinate, '-pix_fmt', 'rgb24', '-f', 'rawvideo', 'pipe:1'], 'buffer')];
}

async function test(exe, scratch) {
  await fs.mkdir(scratch, {recursive: true});
  const manifest = await fixture(scratch);
  const native = await startNative(exe, path.join(scratch, 'runtime'), manifest);
  const {page} = native;
  const pictureSelector = '#asset-preview .cg-live-layer';
  const pictures = page.locator(pictureSelector);
  const video = page.locator(pictureSelector + ':is(video)');
  const still = page.locator(pictureSelector + ':is(img)');
  const imagePath = name => path.join(scratch, name + '.png');
  const screenshot = name => page.screenshot({path: imagePath(name), scale: 'css', timeout: 8000});
  const wait = (predicate, value) => page.waitForFunction(predicate, value, {timeout: 10_000});
  const seek = frame => page.evaluate(position => window.CutgrainWorkbench.seek(position), frame);
  const center = async locator => {
    const box = await locator.boundingBox();
    assert.ok(box && box.width > 10 && box.height > 10, 'The picture must be drawn on the Program monitor');
    return {x: box.x + box.width / 2, y: box.y + box.height / 2};
  };
  const videoAt = seconds => wait(expected => {
    const player = document.querySelector('#asset-preview video');
    return player?.readyState >= 2 && !player.seeking && Math.abs(player.currentTime - expected) < 0.03;
  }, seconds);
  const pageErrors = [], pixels = {};
  page.on('pageerror', error => pageErrors.push(error.message));
  try {
    await page.setViewportSize({width: 1360, height: 850});
    await wait(() => window.CutgrainWorkbench && overlays.length === 2 && clips.length === 1 && $('player').readyState >= 2);
    await page.locator('#cg-source-name').click();
    assert.equal(await page.evaluate(() => document.activeElement.id), 'cg-source');
    await page.keyboard.press('ArrowRight');
    assert.equal(await page.evaluate(() => window.CutgrainWorkbench.timelineFrame()), 0);
    await page.locator('#preview-frame').click({position: {x: 12, y: 12}});
    assert.equal(await page.evaluate(() => document.activeElement.id), 'cg-program');
    await page.keyboard.press('ArrowRight');
    assert.equal(await page.evaluate(() => window.CutgrainWorkbench.timelineFrame()), 1);

    await seek(11);
    assert.equal(await pictures.count(), 0, 'No picture before the video overlay starts');
    await seek(12);
    await videoAt(0.25);
    const videoCenter = await center(video);
    await screenshot('video-at-in');
    const [red, green, blue] = pixels.videoAtIn = await pixel(imagePath('video-at-in'), videoCenter);
    assert.ok(red > 190 && green < 120 && blue < 90, 'The first displayed overlay frame is orange');

    await page.locator('#cg-program-play').click();
    await wait(() => {
      const player = document.querySelector('#asset-preview video');
      return window.CutgrainWorkbench.isPlayingLive() && player && !player.paused && player.muted && player.currentTime >= 0.48;
    });
    await page.locator('#cg-program-play').click();
    await wait(() => document.querySelector('#asset-preview video')?.paused);
    await seek(25);
    assert.equal(await still.count(), 0, 'A fractional start excludes the preceding frame');
    await seek(26);
    await still.evaluate(image => image.decode());
    await videoAt(0.25 + 14 / 24);
    const stillCenter = await center(still);
    await screenshot('fractional-frame');
    const [markerR, markerG, markerB] = pixels.marker = await pixel(imagePath('fractional-frame'), stillCenter);
    assert.ok(markerR < 145 && markerG > 220 && markerB < 95, 'The PNG contributes the single intended green frame');
    await seek(27);
    assert.equal(await still.count(), 0, 'The next frame excludes the fractional end');

    await seek(36);
    await videoAt(1.25);
    await screenshot('video-after-seek');
    const [seekR, seekG, seekB] = pixels.videoAfterSeek = await pixel(imagePath('video-after-seek'), videoCenter);
    assert.ok(seekR < 90 && seekG > 90 && seekB > 200, 'A forward seek replaces the video overlay with its later blue frame');
    await seek(71);
    await videoAt(0.25 + 59 / 24);
    await seek(72);
    assert.equal(await pictures.count(), 0, 'The exact end frame releases the video overlay');
    await wait(() => $('player').readyState >= 2 && !$('player').seeking);
    await screenshot('after-pictures');
    const [baseR, baseG, baseB] = pixels.base = await pixel(imagePath('after-pictures'), videoCenter);
    assert.ok(baseR >= 25 && baseR < 65 && baseG >= 45 && baseG < 85 && baseB >= 55 && baseB < 100,
      'The base picture is restored where the live overlay was');

    await seek(36);
    await videoAt(1.25);
    await page.locator('#preview-button').click();
    await page.waitForFunction(() => $('player').dataset.rendered === 'true' && $('player').readyState >= 2,
      null, {timeout: 45_000});
    assert.equal(await pictures.count(), 0, 'The composed preview clears independently mounted live pictures');
    const activity = page.locator('#cg-activity');
    await activity.waitFor({state: 'hidden', timeout: 8500});
    await page.locator('#cg-activity-toggle').click();
    await activity.waitFor();
    await page.locator('#cg-tab-effects').click();
    await activity.waitFor({state: 'hidden'});
    assert.equal(await page.evaluate(() => window.CutgrainWorkbench.activePanel()), 'effects');
    assert.deepEqual(pageErrors, []);
    await fs.writeFile(path.join(scratch, 'layer-preview.json'), JSON.stringify({passed: true, pixels, pageErrors}, null, 2));
  } catch (error) {
    const state = await page.evaluate(() => ({
      frame: window.CutgrainWorkbench.timelineFrame(),
      clipPreviewTime: selectedClipPreviewTime(),
      programTime: $('player').currentTime,
      pictures: [...$('asset-preview').children].map(node => ({tag: node.tagName,
        time: node.currentTime, ready: node.readyState, paused: node.paused})),
    })).catch(() => null);
    await fs.writeFile(path.join(scratch, 'layer-preview.json'), JSON.stringify({
      passed: false, state, pixels, pageErrors, error: error.message,
    }, null, 2));
    await screenshot('failure').catch(() => {});
    throw error;
  } finally {
    await quitNative(native);
  }
}

const [exe, scratch] = process.argv.slice(2);
assert.ok(exe && scratch, 'Pass the installed Cutgrain executable and a fresh review folder');
test(path.resolve(exe), path.resolve(scratch)).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
