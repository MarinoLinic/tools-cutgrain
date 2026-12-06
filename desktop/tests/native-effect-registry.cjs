'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const {promisify} = require('node:util');
const exec = promisify(require('node:child_process').execFile);
const {startNative, quitNative} = require('./native-harness.cjs');

const counts = {looks:15, timed:13, transitions:43, graphics:6, motion:19, captions:4, audio:3};
const captionFaces = {
  storybook:'story-serif', 'storybook-reading':'reading-serif',
  'short-bold':'caption-sans', pixel:'pixel-mono',
};
const adjustments = {
  brightness:.14, gamma:1.2, contrast:1.15, saturation:1.1, hue:12, grain:3,
  vignette:.2, blur:.3, sharpen:.2, rgb_split:2, hue_speed:6,
};
const fromEditor = page => page.evaluate(() => project());
const route = (page, name, data) => page.evaluate(([name, data]) =>
  window.VideoToolsDesktop.request('/api/' + name, data), [name, data]);
const index = page => page.locator('#desktop-effects-index');
const group = (page, title) => index(page).locator('section').filter({
  has:page.getByRole('heading', {name:title, exact:true}),
});
const values = locator => locator.evaluate(select => Array.from(select.options, option => option.value).filter(Boolean));
const sameOptions = (actual, expected, label) => assert.deepEqual([...actual].sort(), [...expected].sort(), label);
const defaultLast = (ids, original) => [...ids.filter(id => id !== original), original];

async function makeFixture(scratch) {
  const sources = ['Lantern bay.mp4', 'Western point.mp4'];
  const styles = [['0x37606e','0x263e50','0xf8c28c',34,440], ['0x554d6a','0x353955','0xf1996e',213,660]];
  for (const [i, [sky, sea, light, x, hz]] of styles.entries()) {
    await exec('ffmpeg', ['-v','error','-nostdin','-filter_threads','1',
      '-f','lavfi','-i','color=' + sky + ':s=320x180:r=24:d=3',
      '-f','lavfi','-i','sine=frequency=' + hz + ':sample_rate=48000:duration=3',
      '-vf','drawbox=x=0:y=105:w=320:h=75:c=' + sea + ':t=fill,drawbox=x=' + x +
        ':y=24:w=28:h=28:c=' + light + ':t=fill,drawbox=x=159:y=66:w=12:h=48:c=0xeedbc0:t=fill',
      '-c:v','libx264','-threads','1','-pix_fmt','yuv420p','-c:a','aac','-shortest','-n',
      path.join(scratch,sources[i])], {windowsHide:true, timeout:12_000});
  }
  const manifest = {
    version:1, canvas:{width:320,height:180,fps:24,fit:'contain'},
    clips:sources.map(source => ({path:source,duration:2.375,transition:{type:'cut'}})),
    texts:[{text:'The northern harbor',start:.25,end:3.25,size:23,y:.83}],
    overlays:[{path:sources[1],name:'Harbor insert',start:.5,end:3,width:.21,x:.86,y:.15}],
    export:{filename:'Harbor lesson.mp4',quality:20,codec:'h264',audio_bitrate:192},
  };
  const manifestPath = path.join(scratch,'Harbor lesson.json');
  await fs.writeFile(manifestPath, JSON.stringify(manifest,null,2) + '\n');
  return manifestPath;
}

async function openIndex(page, term = '') {
  await page.locator('#desktop-effects-button').click();
  await index(page).locator('input[type="search"]').fill(term);
}

async function jump(page, label, title) {
  await openIndex(page);
  await group(page,label).getByRole('button',{name:new RegExp('^' + RegExp.escape(title) + '(?: |$)')}).click();
  await index(page).waitFor({state:'hidden'});
}

async function checkLooks(page, config, tested) {
  const scopes = {
    clip:['Clip','Color & looks','#clip-effects'],
    movie:['Movie','Color & looks','#global-effects'],
    converter:['Converter','Converter effects','#convert-effects'],
  };
  for (const [scope,[label,title,container]] of Object.entries(scopes)) {
    await jump(page,label,title);
    const select = page.locator(container + ' select[data-fx="preset"]');
    sameOptions(await values(select),Object.keys(config.effects),scope + ' looks');
    const active = () => page.evaluate(scope => {
      if (scope === 'converter') return {...convertEffects};
      return scope === 'clip' ? project().clips[0].effects : project().effects;
    },scope);
    tested.looks[scope] = [];
    for (const id of defaultLast(Object.keys(config.effects),'none')) {
      await select.selectOption(id);
      assert.equal((await active()).preset,id,scope + ' look: ' + id);
      tested.looks[scope].push(id);
    }
    const ids = await page.locator(container + ' input[data-fx]').evaluateAll(nodes => nodes.map(node => node.dataset.fx));
    sameOptions(ids,Object.keys(adjustments),scope + ' adjustments');
    tested.adjustments[scope] = [];
    for (const [key,number] of Object.entries(adjustments)) {
      await page.locator(container + ' input[data-fx="' + key + '"]').fill(String(number));
      assert.equal((await active())[key],number,scope + ' adjustment: ' + key);
      tested.adjustments[scope].push(key);
    }
  }
  await page.locator('#convert-kind').selectOption('audio');
  await page.locator('#convert-effects').waitFor({state:'hidden'});
  await page.locator('#convert-kind').selectOption('convert');
  await page.locator('#convert-effects').waitFor({state:'visible'});
  tested.disabled.push('Converter audio-only mode hides picture looks');
  await jump(page,'Clip','Color & looks');
  await page.locator('#clip-effects select[data-fx="preset"]').selectOption('screen-print');
  await jump(page,'Movie','Color & looks');
  await page.locator('#global-effects select[data-fx="preset"]').selectOption('halation');
}

async function checkTimed(page, config, tested) {
  const scopes = {
    clip:['Clip','#clip-effects','shutter-smear'],
    movie:['Movie','#global-effects','film-burn'],
  };
  for (const [scope,[label,container,keep]] of Object.entries(scopes)) {
    await jump(page,label,'Timed effects');
    const panel = page.locator(container + ' .timed-effects');
    const preset = panel.locator('[data-accent-preset]');
    sameOptions(await values(preset),Object.keys(config.timed_effects),scope + ' timed effects');
    tested.timed[scope] = [];
    for (const [id,spec] of Object.entries(config.timed_effects)) {
      await preset.selectOption(id);
      await panel.locator('[data-accent-add]').click();
      const p = await fromEditor(page);
      const current = (scope === 'clip' ? p.clips[0].effects.accents : p.effects.accents).at(-1);
      assert.equal(current.type,id,scope + ' did not add ' + id);
      assert.equal(current.start,0);
      assert.equal(current.duration,Math.round(spec.duration * 24)/24);
      assert.equal(current.strength,spec.strength);
      if (spec.positioned) assert.deepEqual([current.x,current.y],[.5,.5]);
      if (spec.directional) assert.equal(current.angle,0);
      if (id !== keep) await panel.locator('[data-accent-remove]').last().click();
      tested.timed[scope].push(id);
    }
  }
}

async function checkClipOptions(page, config, tested) {
  await jump(page,'Clip','Transitions');
  const transition = page.locator('#clip-transition');
  sameOptions(await values(transition),Object.keys(config.transitions),'outgoing transition options');
  for (const id of defaultLast(Object.keys(config.transitions),'cut')) {
    await transition.selectOption(id);
    assert.equal((await fromEditor(page)).clips[0].transition.type,id,'transition: ' + id);
    tested.transitions.push(id);
  }
  await transition.selectOption('impulse-wrapped-zoom');
  const clipList = page.locator('details.cg-clip-list');
  if (await clipList.getAttribute('open') === null) await clipList.locator('summary').click();
  await page.locator('#media-list [data-select="1"]').click();
  assert.ok(await transition.isDisabled());
  await page.locator('#last-clip-note').waitFor();
  tested.disabled.push('Last clip has no outgoing transition');
  await page.locator('#media-list [data-select="0"]').click();

  await jump(page,'Clip','Voice & fades');
  const audio = page.locator('#clip-audio-preset');
  sameOptions(await values(audio),Object.keys(config.audio_presets),'clip audio presets');
  for (const id of defaultLast(Object.keys(config.audio_presets),'none')) {
    await audio.selectOption(id);
    assert.equal((await fromEditor(page)).clips[0].audio.preset,id,'audio preset: ' + id);
    tested.audio.push(id);
  }
  await audio.selectOption('impulse-thin-voice');
}

async function checkGraphics(page, config, tested) {
  await jump(page,'Layers','Stock graphics');
  const select = page.locator('#graphic-preset');
  sameOptions(await values(select),Object.keys(config.graphic_presets),'stock graphic options');
  for (const [id,label] of Object.entries(config.graphic_presets)) {
    const before = (await fromEditor(page)).overlays.length;
    await select.selectOption(id);
    const posted = page.waitForResponse(response => new URL(response.url()).pathname === '/api/graphic-preset' &&
      response.request().method() === 'POST');
    await page.locator('#add-graphic').click();
    const response = await posted;
    const stock = await response.json();
    assert.ok(response.ok(),label + ': ' + (stock.error || 'API rejected the graphic'));
    await page.waitForFunction(label => $('graphic-status').textContent === label + ' added.',label);
    const additions = (await fromEditor(page)).overlays.slice(before);
    assert.equal(additions.length,['letterbox-open','scan-line'].includes(id) ? 2 : 1,label);
    additions.forEach((item,i) => {
      assert.equal(item.name,stock.overlays[i].name);
      assert.equal(item.path,stock.overlays[i].path);
      assert.ok(item.end > item.start);
    });
    tested.graphics[id] = additions.length;
    if (id !== 'prismatic-ring') {
      for (let i = additions.length + before - 1; i >= before; i--) {
        await page.locator('[data-remove-overlay="' + i + '"]').click();
      }
    }
  }
}

async function checkCaptionStyles(page,tested) {
  await jump(page,'Layers','Caption styles');
  const select = page.locator('#desktop-caption-style');
  sameOptions(await values(select),Object.keys(captionFaces),'caption style options');
  await page.locator('#desktop-caption-target').selectOption('0');
  for (const [id,font] of Object.entries(captionFaces)) {
    await select.selectOption(id);
    await page.locator('#desktop-caption-apply').click();
    await page.waitForFunction(font => project().texts[0].font_face === font,font);
    assert.equal((await fromEditor(page)).texts[0].text,'The northern harbor');
    tested.captions[id] = font;
  }
  await select.selectOption('storybook-reading');
  await page.locator('#desktop-caption-apply').click();
  await page.waitForFunction(() => project().texts[0].font_face === 'reading-serif');
}

function checkRecipe(layer,id,spec,fps) {
  if (spec.zoom !== undefined) {
    assert.equal(layer.motion,'none');
    const index = id === 'beat-punch-out' ? 0 : id === 'beat-punch-in' ? 1 : layer.keyframes.length - 1;
    assert.equal(layer.keyframes[index].zoom,spec.zoom,id + ' zoom');
    if (id === 'zoom-into-cut') assert.equal(layer.keyframes.at(-1).time,(Math.round(layer.duration * fps)-1)/fps);
    return;
  }
  const approx = (value,expected) => assert.ok(Math.abs(value-expected)<1e-6,id + ': ' + value + ' expected ' + expected);
  if (spec.reveal_from !== undefined) {
    assert.equal(layer.reveal.from,spec.reveal_from);
    approx(layer.reveal.duration,spec.duration);
  } else if (spec.direction) {
    const key = spec.anchor === 'in' ? 'entrance' : 'exit';
    assert.equal(layer[key].type,spec.direction);
    approx(layer[key].duration,spec.duration);
    if (spec.travel !== undefined) assert.equal(layer[key].travel,spec.travel);
    if (spec.fade) approx(layer.fade_in,spec.duration);
  } else if (id === 'label-enter-left' || id === 'label-exit-right') {
    const incoming = id === 'label-enter-left';
    const movement = incoming ? layer.entrance : layer.exit;
    assert.equal(movement.type,incoming?'left':'right');
    assert.equal(movement.ease,incoming?'reference-in':'reference-out');
    approx(movement.duration,spec.duration);
  } else {
    assert.equal(id,'picture-slide-left');
    assert.equal(layer.entrance.type,'right');
    assert.equal(layer.exit.type,'left');
    approx(layer.entrance.duration,spec.duration);
    approx(layer.exit.duration,spec.duration);
  }
}

async function checkMotion(page,recipes,tested) {
  const dialog = page.locator('#desktop-motion-dialog');
  for (const [id,spec] of Object.entries(recipes)) {
    await openIndex(page,id);
    await group(page,'Motion presets').getByRole('button').click();
    await dialog.waitFor();
    assert.equal(await dialog.locator('#desktop-motion-recipe').inputValue(),id);
    tested.motion[id] = [];
    for (const collection of spec.targets) {
      await dialog.locator('#desktop-motion-target').selectOption(collection + ':0');
      await dialog.locator('#desktop-motion-recipe').selectOption(id);
      const posted = page.waitForResponse(response => new URL(response.url()).pathname === '/api/desktop/motion' &&
        response.request().method() === 'POST');
      await dialog.locator('#desktop-motion-apply').click();
      const response = await posted;
      const result = await response.json();
      assert.ok(response.ok(),id + ' on ' + collection + ': ' + (result.error || 'API rejected the preset'));
      await page.waitForFunction(() => document.querySelector('.desktop-motion-status').textContent.endsWith(' applied.'));
      const state = await fromEditor(page);
      checkRecipe(state[collection][0],id,spec,state.canvas.fps);
      tested.motion[id].push(collection);
    }
    await dialog.getByRole('button',{name:'Close motion presets'}).click();
  }
}

async function checkCombined(page) {
  const {project,duration} = await route(page,'validate',{project:await fromEditor(page)});
  assert.equal(project.clips.length,2);
  assert.equal(project.clips[0].effects.preset,'screen-print');
  assert.equal(project.effects.preset,'halation');
  assert.deepEqual(project.clips[0].effects.accents.map(item => item.type),['shutter-smear']);
  assert.deepEqual(project.effects.accents.map(item => item.type),['film-burn']);
  assert.equal(project.clips[0].audio.preset,'impulse-thin-voice');
  assert.equal(project.clips[0].transition.type,'impulse-wrapped-zoom');
  assert.ok(project.clips[0].keyframes.length >= 2);
  assert.equal(project.texts[0].font_face,'reading-serif');
  assert.equal(project.texts[0].reveal.from,.14);
  assert.ok(project.overlays.some(item => item.name === 'Prismatic ring'));
  assert.ok(project.overlays[0].exit.duration > 0);
  return {duration,fps:project.canvas.fps,clips:project.clips.length,overlays:project.overlays.length,
    captions:project.texts.length,transition:project.clips[0].transition.type};
}

async function main() {
  const [folder,candidate] = process.argv.slice(2);
  if (!folder) throw new Error('Supply a fresh scratch folder.');
  const scratch = path.resolve(folder);
  const exe = path.resolve(candidate || path.join(__dirname,'../../.local/desktop/cutgrain.exe'));
  await fs.mkdir(scratch,{recursive:true});
  const review = await startNative(exe,scratch,await makeFixture(scratch));
  const {page} = review;
  page.setDefaultTimeout(7500);
  const tested = {looks:{},adjustments:{},timed:{},transitions:[],graphics:{},motion:{},captions:{},audio:[],disabled:[]};
  const receipt = {expectedCounts:counts, progress:[], tested};
  const errors = [];
  page.on('pageerror',error => errors.push(error.message.replace(/#[A-Za-z0-9_-]+/g,'#[session]')));
  try {
    await page.locator('#desktop-effects-button').waitFor();
    await page.waitForFunction(() => project().clips.length === 2);
    const config = await route(page,'config');
    const {recipes} = await route(page,'desktop/motion');
    const declared = {
      looks:Object.keys(config.effects).length,timed:Object.keys(config.timed_effects).length,
      transitions:Object.keys(config.transitions).length,graphics:Object.keys(config.graphic_presets).length,
      motion:Object.keys(recipes).length,captions:(await values(page.locator('#desktop-caption-style'))).length,
      audio:Object.keys(config.audio_presets).length,
    };
    assert.deepEqual(declared,counts);
    receipt.declaredCounts = declared;
    await checkLooks(page,config,tested);
    receipt.progress.push('All looks and color controls mutated real editor or Converter state.');
    await checkTimed(page,config,tested);
    receipt.progress.push('Every timed effect was added at clip and movie scope.');
    await checkClipOptions(page,config,tested);
    await checkGraphics(page,config,tested);
    await checkCaptionStyles(page,tested);
    receipt.progress.push('Every transition, audio preset, stock graphic, and caption style was applied.');
    await checkMotion(page,recipes,tested);
    receipt.progress.push('Every named motion recipe was applied on each supported layer type.');
    receipt.combined = await checkCombined(page);
    assert.deepEqual(errors,[]);
    receipt.applications = {
      looks:Object.values(tested.looks).flat().length,adjustments:Object.values(tested.adjustments).flat().length,
      timed:Object.values(tested.timed).flat().length,transitions:tested.transitions.length,
      graphics:Object.keys(tested.graphics).length,motion:Object.values(tested.motion).flat().length,
      captions:Object.keys(tested.captions).length,audio:tested.audio.length,
    };
    await page.evaluate(() => window.scrollTo(0,0));
    await openIndex(page,'shutter smear');
    for (const name of ['Clip','Movie']) await group(page,name).getByRole('button',{name:/^Directional shutter smear/}).waitFor();
    await page.screenshot({path:path.join(scratch,'effect-registry-native.png'),animations:'disabled'});
    await index(page).getByRole('button',{name:'Close effects'}).click();
  } catch (error) {
    receipt.error = error.message.replace(/#[A-Za-z0-9_-]+/g,'#[session]');
    receipt.pageErrors = errors;
    await page.screenshot({path:path.join(scratch,'effect-registry-failure.png'),animations:'disabled'}).catch(() => {});
    throw error;
  } finally {
    try {
      await page.evaluate(() => {
        for (const modal of document.querySelectorAll('dialog[open]')) modal.close();
        for (const popover of document.querySelectorAll(':popover-open')) popover.hidePopover();
      }).catch(() => {});
      await quitNative(review);
      receipt.cleanOwnedExit = true;
    } catch (error) {
      receipt.cleanOwnedExit = false;
      receipt.teardownError = error.message;
      if (!receipt.error) throw error;
    } finally {
      await fs.writeFile(path.join(scratch,'native-effect-registry.json'),JSON.stringify(receipt,null,2)+'\n');
    }
  }
  console.log(JSON.stringify({counts:receipt.declaredCounts,applications:receipt.applications,
    combined:receipt.combined,cleanOwnedExit:receipt.cleanOwnedExit}));
}

main().catch(error => {
  console.error(String(error).replace(/#[A-Za-z0-9_-]+/g,'#[session]'));
  process.exitCode = 1;
});
