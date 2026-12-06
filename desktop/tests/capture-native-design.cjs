'use strict';
const fs = require('node:fs/promises');
const path = require('node:path');
const assert = require('node:assert/strict');
const {promisify} = require('node:util');
const exec = promisify(require('node:child_process').execFile);
const {setTimeout: delay} = require('node:timers/promises');
const {startNative, quitNative} = require('./native-harness.cjs');

async function ready(page) {
  await page.waitForFunction(() => typeof config === 'object' &&
    typeof clips !== 'undefined' && clips.length > 1 &&
    $('player').readyState >= HTMLMediaElement.HAVE_FUTURE_DATA && !$('player').seeking);
  await page.evaluate(async () => {
    const video = $('player');
    video.muted = true;
    await video.play();
  });
  await delay(350);
  await page.evaluate(() => $('player').pause());
  await delay(320);
}

function quote(file) { return "'" + file.replaceAll('\\','/').replaceAll("'", "'\\''") + "'"; }

async function motion(review, root) {
  const {page, context} = review;
  const session = await context.newCDPSession(page);
  const pictures = [];
  session.on('Page.screencastFrame', frame => {
    session.send('Page.screencastFrameAck', {sessionId:frame.sessionId}).catch(()=>{});
    if (pictures.length < 190) pictures.push({t:frame.metadata.timestamp, data:frame.data});
  });
  await page.setViewportSize({width:1152,height:752});
  await page.evaluate(() => { $('player').pause(); scrollTo({top:0,behavior:'instant'}); });
  await session.send('Page.startScreencast', {format:'jpeg',quality:81,maxWidth:1152,maxHeight:752,everyNthFrame:1});
  await delay(500);
  await page.locator('#cg-bin-list .cg-bin-row').nth(1).click();
  await page.waitForFunction(() => $('cg-source-video').readyState >= HTMLMediaElement.HAVE_METADATA);
  await delay(450);
  await page.getByRole('button',{name:'Inspector',exact:true}).click();
  await delay(450);
  const fraction = await page.evaluate(() => {
    const start = clipFrames(clipTime(1));
    const step = Math.min(12, Math.max(0,clipFrames(clips[1].duration)-1));
    return (start + step) / clipFrames(total());
  });
  const ruler = await page.locator('.cg-ruler').boundingBox();
  await page.mouse.click(ruler.x + fraction * ruler.width, ruler.y + ruler.height / 2);
  await page.waitForFunction(() => selected === 1 && $('player').readyState >= 2);
  await delay(450);
  await page.getByRole('button',{name:'Inspector',exact:true}).click();
  await delay(500);
  await page.mouse.move(3,3);
  const clipList = page.locator('.cg-clip-list');
  if (await clipList.getAttribute('open') === null) await clipList.locator('summary').click();
  await page.locator('.media-card').nth(1).hover();
  await page.locator('#desktop-clip-card').waitFor();
  await delay(480);
  await page.locator('#desktop-effects-button').click();
  await page.locator('#desktop-effects-index input').fill('shutter');
  await delay(760);
  await session.send('Page.stopScreencast');
  await page.screenshot({path:path.join(root,'effects-palette.png'),animations:'disabled'});
  await page.locator('#desktop-effects-index input').fill('scale 150');
  await page.locator('#desktop-effects-index button').filter({hasText:'scale 150'}).click();
  await page.locator('#desktop-motion-dialog').waitFor();
  await page.screenshot({path:path.join(root,'motion-library.png'),animations:'disabled'});
  await page.getByRole('button',{name:'Close motion presets'}).click();
  assert.ok(pictures.length >= 12, 'Capture real compositor frames throughout the motion sequence');

  const frames = path.join(root,'motion-frames');
  await fs.mkdir(frames);
  const entries = [];
  const first = pictures[0].t ?? 0;
  let previous = -1;
  for (const [i, picture] of pictures.entries()) {
    const current = picture.t == null ? i / 24 : picture.t - first;
    if (current <= previous) continue;
    const filename = path.join(frames, 'frame-' + String(i).padStart(3,'0') + '.jpg');
    await fs.writeFile(filename,Buffer.from(picture.data,'base64'));
    entries.push({name:filename,t:current});
    previous = current;
  }
  const lines = ['ffconcat version 1.0'];
  for (let i=0; i<entries.length; i++) {
    const {name,t} = entries[i];
    lines.push('file ' + quote(name));
    const duration = i+1 < entries.length ? entries[i+1].t - t : .75;
    lines.push('duration ' + Math.max(.02,Math.min(1.5,duration)).toFixed(6));
  }
  lines.push('file ' + quote(entries.at(-1).name));
  const manifest = path.join(root,'capture.ffconcat');
  await fs.writeFile(manifest,lines.join('\n')+'\n');
  const output = path.join(root,'desktop-interactions.mp4');
  await exec('ffmpeg',['-hide_banner','-v','error','-nostdin','-f','concat','-safe','0','-i',manifest,
    '-vf','fps=24,scale=trunc(iw/2)*2:trunc(ih/2)*2','-an','-c:v','libx264','-threads','2',
    '-crf','23','-pix_fmt','yuv420p','-movflags','+faststart','-n',output],{windowsHide:true,timeout:30000});
  const result = await exec('ffprobe',['-v','error','-show_entries','stream=codec_name,width,height,nb_frames,duration',
    '-of','json',output],{windowsHide:true,timeout:10000});
  const probe = JSON.parse(result.stdout).streams[0];
  assert.ok(probe.codec_name === 'h264' && Number(probe.duration) >= 2.1);
  return {capturedFrames:entries.length,encoded:probe};
}

async function main() {
  const [exe, manifest, directory] = process.argv.slice(2).map(p=>path.resolve(p));
  assert.ok(exe && manifest && directory, 'Pass the app, a two-shot manifest and a new QA directory');
  await fs.mkdir(directory,{recursive:true});
  for (const baseline of [true,false]) {
    const review = await startNative(exe,path.join(directory,baseline?'baseline':'desktop'),manifest,baseline);
    try {
      await ready(review.page);
      await review.page.screenshot({path:path.join(directory,baseline?'original-editor.png':'desktop-editor.png'),
        animations:'disabled'});
      if (!baseline) {
        const recording = await motion(review,directory);
        await fs.writeFile(path.join(directory,'design-capture.json'),JSON.stringify(recording,null,2)+'\n');
        console.log(JSON.stringify(recording));
      }
    } finally { await quitNative(review); }
  }
}
main().catch(error=>{
  console.error(String(error).replace(/#[A-Za-z0-9_-]+/g,'#[session]'));
  process.exitCode = 1;
});
