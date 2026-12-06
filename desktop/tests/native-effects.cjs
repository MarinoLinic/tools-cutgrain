'use strict';
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs/promises');
const {promisify} = require('node:util');
const {execFile} = require('node:child_process');
const exec = promisify(execFile);
const {setTimeout: delay} = require('node:timers/promises');
const {startNative, quitNative} = require('./native-harness.cjs');

const recipeNames = [
  'label-enter-left', 'label-exit-right', 'picture-slide-left', 'camera-zoom-in',
  'zoom-into-cut', 'beat-punch-in', 'beat-punch-out', 'impulse-scale-125',
  'impulse-scale-150', 'impulse-below-fade-appear', 'impulse-outro-type',
  'impulse-left-in', 'impulse-left-out', 'impulse-right-in', 'impulse-right-out',
  'impulse-top-in', 'impulse-top-out', 'impulse-bottom-in', 'impulse-bottom-out'
].sort();

async function makeFixtures(root) {
  const sources = ['Harbor.mp4', 'Headland.mp4'];
  const styles = [
    ['0x3a7682', '0x234f62', '0xffc690', 37, 440],
    ['0x765276', '0x563857', '0xffa66a', 141, 660],
  ];
  for (const [i, [sky, sea, sun, x, hz]] of styles.entries()) {
    await exec('ffmpeg', ['-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
      '-f', 'lavfi', '-i', 'color=c=' + sky + ':s=192x108:r=24:d=2',
      '-f', 'lavfi', '-i', 'sine=frequency=' + hz + ':sample_rate=48000:duration=2',
      '-vf', 'drawbox=x=0:y=64:w=192:h=44:c=' + sea + ':t=fill,drawbox=x=' + x +
        ':y=15:w=14:h=14:c=' + sun + ':t=fill,drawbox=x=92:y=42:w=8:h=28:c=0xeedbc0:t=fill',
      '-shortest', '-c:v', 'libx264', '-threads', '1', '-pix_fmt', 'yuv420p', '-c:a', 'aac',
      path.join(root, sources[i])], {windowsHide:true, timeout:10000});
  }
  const fixture = path.join(root, 'shots.json');
  const manifest = {
    version:1, canvas:{width:192,height:108,fps:24,fit:'contain'},
    clips:sources.map(source => ({path:source,duration:1.5,transition:{type:'cut'}})),
    texts:[{text:'Life at the harbor',start:0.1,end:1.85,size:15,y:0.8}],
    annotations:[{points:[[.44,.35],[.55,.35],[.55,.68],[.44,.68]],start:.5,end:1}],
    export:{filename:'harbor.mp4',quality:20,codec:'h264',audio_bitrate:192}
  };
  await fs.writeFile(fixture, JSON.stringify(manifest,null,2));
  return fixture;
}

const effects = page => page.locator('#desktop-effects-index');
const projectInUi = page => page.evaluate(() => project());
const textButton = (root, label) => root.getByRole('button',{name:new RegExp('^'+RegExp.escape(label)+'(?: |$)','i')});
const section = (page, group) => effects(page).locator('section').filter({
  has: page.getByRole('heading', {name:group,exact:true})
});
async function openEffects(page, query) {
  await page.locator('#desktop-effects-button').click();
  await effects(page).locator('input[type=search]').fill(query);
}
async function chooseEffect(page, term, group, title) {
  await openEffects(page, term);
  const button = textButton(section(page,group),title);
  await (group==='Movie' ? button.filter({hasNotText:'Converter effects'}) : button).click();
  await effects(page).waitFor({state:'hidden'});
}
const route = (page, name, request) => page.evaluate(([name,request]) =>
  window.VideoToolsDesktop.request('/api/' + name, request), [name,request]);

async function addTimedEffect(page, term, group, title, scope) {
  await chooseEffect(page, term, group, title);
  const timed = page.locator(scope + ' .timed-effects');
  await timed.locator('[data-accent-add]').click();
  assert.equal(await timed.locator('.accent-item').count(), 1);
}

async function motion(page, query, title, expectedLayer, expectedRecipe) {
  await openEffects(page, query);
  await textButton(section(page,'Motion presets'),title).click();
  const dialog = page.locator('#desktop-motion-dialog');
  await dialog.waitFor();
  assert.match(await dialog.locator('#desktop-motion-target').inputValue(), expectedLayer);
  assert.equal(await dialog.locator('#desktop-motion-recipe').inputValue(), expectedRecipe);
  await dialog.locator('#desktop-motion-apply').click();
  await page.waitForFunction(() => document.querySelector('.desktop-motion-status').textContent.endsWith(' applied.'));
  await dialog.getByRole('button',{name:'Close motion presets'}).click();
}

async function awaitJob(page, id) {
  for (let retries = 0; retries < 120; retries++) {
    const job = await route(page, 'job?id=' + encodeURIComponent(id));
    if (job.status === 'complete') return job.result;
    if (job.status === 'failed' || job.status === 'cancelled') throw new Error('Render ' + job.status + ': ' + job.error);
    await delay(250);
  }
  throw new Error('Rendered preview did not finish in 30 seconds.');
}

async function previewFromControl(page) {
  const response = page.waitForResponse(resp => new URL(resp.url()).pathname === '/api/start' &&
    resp.request().method() === 'POST');
  await page.locator('#preview-button').click();
  const accepted = await response;
  const started = await accepted.json();
  if (!accepted.ok()) throw new Error(started.error || 'Render preview rejected');
  const preview = await awaitJob(page, started.id);
  await page.waitForFunction(() => $('player').dataset.rendered === 'true' &&
    $('player').readyState >= HTMLMediaElement.HAVE_METADATA);
  const playback = await page.evaluate(async () => {
    const player = $('player');
    const before = player.currentTime;
    await player.play();
    return {duration:player.duration, muted:player.muted, before};
  });
  await page.waitForFunction(before => $('player').currentTime > before + 0.12, playback.before);
  await page.locator('#player').evaluate(player => player.pause());
  assert.equal(playback.muted, false);
  return {path:preview.files[0], playbackSeconds:playback.duration, muted:playback.muted};
}

async function quickPreview(page, project) {
  const job = await route(page, 'start', {kind:'render', preview:true, project});
  return (await awaitJob(page, job.id)).files[0];
}

async function probe(file) {
  const {stdout} = await exec('ffprobe', ['-v', 'error', '-count_frames', '-show_streams',
    '-of', 'json', file], {windowsHide:true, timeout:10000});
  return JSON.parse(stdout).streams;
}

async function rawFrame(file, frame) {
  const {stdout} = await exec('ffmpeg', ['-v', 'error', '-nostdin', '-threads','1',
    '-filter_threads','1', '-i',file, '-vf','select=eq(n\\,' + frame + '),format=rgb24',
    '-frames:v','1', '-threads','1', '-f','rawvideo','pipe:1'],
  {encoding:'buffer', windowsHide:true, timeout:10000});
  assert.ok(stdout.length > 10000, 'Decoded a full RGB comparison frame');
  return stdout;
}
function pixelDistance(left,right) {
  assert.equal(left.length,right.length);
  let difference=0;
  for(let i=0;i<left.length;i++) difference+=Math.abs(left[i]-right[i]);
  return difference/left.length;
}

async function soundRms(file) {
  const {stdout} = await exec('ffmpeg', ['-v','error','-nostdin','-i',file, '-ss','0.3',
    '-t','0.3','-vn','-ac','1','-ar','24000','-f','s16le','pipe:1'], {
    encoding:'buffer',windowsHide:true,timeout:10000
  });
  assert.equal(stdout.length,14400);
  let sum = 0;
  for(let i=0;i<stdout.length;i+=2) sum += stdout.readInt16LE(i) ** 2;
  return Math.sqrt(sum/(stdout.length/2));
}

async function saveCopy(page, folder) {
  await page.locator('#save-project').click();
  await page.locator('#dialog-paths').fill(folder);
  await page.locator('#dialog-submit').click();
  // Save automatically reloads the published copy. This waits for both output and the UI receipt.
  await page.waitForFunction(expected => projectPath?.replaceAll('\\', '/') === expected,
    path.join(folder,'project.json').replaceAll('\\', '/'));
  return JSON.parse(await fs.readFile(path.join(folder,'project.json'),'utf8'));
}

async function main() {
  const scratch = path.resolve(process.argv[2]);
  const exe = path.resolve(process.argv[3] || path.join(__dirname, '../../.local/desktop/cutgrain.exe'));
  await fs.mkdir(scratch,{recursive:true});
  const fixture = await makeFixtures(scratch);
  const review = await startNative(exe, scratch, fixture);
  const {page} = review;
  page.setDefaultTimeout(9500);
  const progress = [];
  const pageErrors = [];
  page.on('pageerror', error => pageErrors.push(error.message.replace(/#[A-Za-z0-9_-]+/g,'#[session]')));
  try {
    await page.locator('#desktop-effects-button').waitFor();
    await page.waitForFunction(() => !!projectPath && clips.length === 2);
    const outline = page.locator('#annotation-preview');
    const player = page.locator('#player');
    await page.waitForFunction(() => $('player').readyState >= HTMLMediaElement.HAVE_METADATA);
    assert.equal(await outline.isVisible(), false, 'The timed outline is hidden before its start');
    await player.evaluate(element => { element.currentTime = .51; });
    await outline.locator('polygon').waitFor({state:'visible'});
    await player.evaluate(element => { element.currentTime = 1.01; });
    await outline.waitFor({state:'hidden'});
    progress.push('Selected-clip highlights follow their authored time interval');
    const config = await route(page, 'config');
    const {recipes} = await route(page, 'desktop/motion');
    assert.deepEqual(Object.keys(recipes).sort(), recipeNames);
    const counts = Object.fromEntries(['effects','timed_effects','graphic_presets','transitions','audio_presets']
      .map(key => [key, Object.keys(config[key]).length]));
    assert.deepEqual(counts,{effects:15,timed_effects:13,graphic_presets:6,transitions:43,audio_presets:3});
    assert.equal(await page.locator('#desktop-caption-style option').count(),5);
    progress.push('Loaded a local two-shot project and validated all effects registry counts');
    await openEffects(page, '');
    await effects(page).getByRole('heading',{name:'Motion',exact:true}).waitFor();
    await page.screenshot({path:path.join(scratch,'effects-index.png'),animations:'disabled'});
    for (const name of recipeNames) {
      await effects(page).locator('input[type=search]').fill(name);
      await section(page,'Motion presets').locator('button').first().waitFor();
    }
    await effects(page).getByRole('button',{name:'Close effects'}).click();

    await chooseEffect(page,'ink halftone','Clip','Ink halftone');
    assert.equal(await page.locator('#clip-effects [data-fx=preset]').inputValue(),'screen-print');
    await chooseEffect(page,'halation','Movie','Warm halation');
    assert.equal(await page.locator('#global-effects [data-fx=preset]').inputValue(),'halation');
    await addTimedEffect(page,'shutter smear','Clip','Directional shutter smear','#clip-effects');
    const angle = page.locator('#clip-effects [data-accent-field=angle]');
    await angle.fill('35');
    await angle.press('Tab');
    await addTimedEffect(page,'film edge burn','Movie','Film edge burn','#global-effects');
    progress.push('Applied two color grades and two timed effects from the Effects menu');

    await chooseEffect(page,'prismatic ring','Layers','Prismatic ring');
    await page.locator('#add-graphic').click();
    await page.waitForFunction(() => $('graphic-status').textContent.includes('Prismatic ring added.'));
    await chooseEffect(page,'caption styles','Layers','Caption styles');
    await page.locator('#desktop-caption-style').selectOption('storybook-reading');
    await page.locator('#desktop-caption-target').selectOption('0');
    await page.locator('#desktop-caption-apply').click();
    await page.waitForFunction(() => document.querySelector('.desktop-caption-status').textContent === 'Caption styled.');
    await chooseEffect(page,'wrapped zoom','Clip','Impulse Note wrapped zoom');
    assert.equal(await page.locator('#clip-transition').inputValue(),'impulse-wrapped-zoom');

    await openEffects(page,'impulse-scale-150');
    await textButton(section(page,'Motion presets'),'Impulse Note · scale 150').click();
    await page.locator('#desktop-motion-dialog').waitFor();
    await page.screenshot({path:path.join(scratch,'motion-preset.png'),animations:'disabled'});
    assert.equal(await page.locator('#desktop-motion-target').inputValue(),'clips:0');
    assert.equal(await page.locator('#desktop-motion-recipe').inputValue(),'impulse-scale-150');
    await page.locator('#desktop-motion-apply').click();
    await page.waitForFunction(() => document.querySelector('.desktop-motion-status').textContent.endsWith(' applied.'));
    await page.getByRole('button',{name:'Close motion presets'}).click();
    await motion(page,'impulse-outro-type','Impulse Note · outro type',/^texts:0$/,'impulse-outro-type');
    progress.push('Applied a stock graphic, caption style, transition, and two Impulse Note motion presets');

    const beforeSave=await projectInUi(page);
    assert.equal(beforeSave.clips[0].effects.accents[0].type,'shutter-smear');
    assert.equal(beforeSave.clips[0].effects.accents[0].angle,35);
    assert.equal(beforeSave.effects.accents[0].type,'film-burn');
    assert.equal(beforeSave.overlays[0].name,'Prismatic ring');
    assert.equal(beforeSave.texts[0].font_face,'reading-serif');
    assert.equal(beforeSave.clips[0].keyframes.at(-1).zoom,1.5);
    assert.deepEqual(beforeSave.texts[0].reveal,{duration:.698,from:.14});
    const savedFolder=path.join(scratch,'Harbor saved');
    const disk=await saveCopy(page,savedFolder);
    assert.equal(disk.clips[0].transition.type,'impulse-wrapped-zoom');
    const reloaded=await projectInUi(page);
    for(const [name,previous] of [['clip',beforeSave.clips[0].effects],['movie',beforeSave.effects]]) {
      const current=name==='clip'?reloaded.clips[0].effects:reloaded.effects;
      assert.equal(current.preset,previous.preset);
      assert.deepEqual(current.accents,previous.accents);
    }
    assert.equal(reloaded.clips[0].keyframes.at(-1).zoom,1.5);
    assert.equal(reloaded.texts[0].font_face,'reading-serif');
    assert.deepEqual(reloaded.texts[0].reveal,{duration:.698,from:.14});
    assert.equal(reloaded.overlays[0].name,'Prismatic ring');
    assert.equal(reloaded.clips[0].transition.type,'impulse-wrapped-zoom');
    assert.deepEqual(reloaded.annotations,beforeSave.annotations);
    progress.push('Saved a portable bundle and reopened all of the checked fields');

    const full=await previewFromControl(page);
    assert.equal(await outline.isVisible(), false, 'Composed playback hides the separate SVG');
    const streams=await probe(full.path);
    const video=streams.find(item=>item.codec_type==='video');
    const audio=streams.find(item=>item.codec_type==='audio');
    assert.ok(video && audio);
    const frames=Number(video.nb_read_frames);
    assert.equal(frames,Math.round(full.playbackSeconds*24));
    const rms=await soundRms(full.path);
    assert.ok(rms>500,'Rendered preview contains audible decoded samples');
    const withoutOverlay=await quickPreview(page,{...reloaded,overlays:[]});
    const overlay=reloaded.overlays[0];
    const start=Math.round(overlay.start*24);
    const middle=start+Math.floor((overlay.end-overlay.start)*24/2);
    const before=start-2;
    const ringDelta=pixelDistance(await rawFrame(full.path,middle),await rawFrame(withoutOverlay,middle));
    const beforeDelta=pixelDistance(await rawFrame(full.path,before),await rawFrame(withoutOverlay,before));
    assert.ok(ringDelta>1,'Prismatic ring changed the intended decoded frame');
    assert.ok(ringDelta>beforeDelta+1,'The overlay is localized to its time span');
    await page.locator('#preview-button').scrollIntoViewIfNeeded();
    await page.screenshot({path:path.join(scratch,'effects-preview.png'),animations:'disabled'});
    assert.deepEqual(pageErrors,[]);
    progress.push('Played composed preview in WebView2 with audio and measured the stock overlay in decoded frames');
    const result={counts, motionRecipes:recipeNames, captionStyles:4, checks:progress,
      preview:{frames,size:[video.width,video.height],audioCodec:audio.codec_name,rms,playingUnmuted:true},
      ring:{middleFrame:middle,beforeFrame:before,middleMeanRgbDelta:ringDelta,beforeMeanRgbDelta:beforeDelta}};
    await fs.writeFile(path.join(scratch,'native-effects.json'),JSON.stringify(result,null,2)+'\n');
    console.log(JSON.stringify(result));
  } catch (error) {
    await page.screenshot({path:path.join(scratch,'failure.png'),animations:'disabled'}).catch(()=>{});
    await fs.writeFile(path.join(scratch,'failure.json'),JSON.stringify({error:error.message,progress,pageErrors},null,2));
    throw error;
  } finally { await quitNative(review); }
}

main().catch(error => {
  console.error(String(error).replace(/#[A-Za-z0-9_-]+(?=(?: |$))/g,'#[session]'));
  process.exitCode = 1;
});
