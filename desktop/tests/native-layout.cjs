'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const {promisify} = require('node:util');
const exec = promisify(require('node:child_process').execFile);
const {startNative, quitNative} = require('./native-harness.cjs');

async function fixtures(root) {
  const sources = ['Harbor – light.mp4', 'Western headland.mp4'];
  const colors = [['0x325d68', '0x3e8495', 37, 440], ['0x5d4167', '0xa56c70', 145, 660]];
  for (const [i, [sky, sea, x, frequency]] of colors.entries()) {
    await exec('ffmpeg', ['-hide_banner', '-v', 'error', '-nostdin', '-n',
      '-f', 'lavfi', '-i', 'color=' + sky + ':s=192x108:r=30:d=2',
      '-f', 'lavfi', '-i', 'sine=frequency=' + frequency + ':sample_rate=48000:duration=2',
      '-vf', 'drawbox=x=0:y=64:w=192:h=44:c=' + sea + ':t=fill,drawbox=x=' + x +
        ':y=15:w=14:h=14:c=0xffbe87:t=fill,drawbox=x=95:y=39:w=6:h=25:c=0xeee0ca:t=fill',
      '-shortest', '-c:v', 'libx264', '-threads', '1', '-pix_fmt', 'yuv420p', '-c:a', 'aac',
      path.join(root, sources[i])], {windowsHide:true, timeout:15000});
  }
  const manifest = {
    version: 1,
    canvas: {width: 192, height: 108, fps: 60, fit: 'contain'},
    clips: sources.map((source, i) => ({
      path: source, duration: 1, transition: {type: 'cut'}, ...(i === 0 ? {catalog_tag: 'look-a'} : {}),
    })),
    texts: [{text: 'Harbor study', start: .1, end: 119 / 60, y: .83, size: 15}],
    provenance: {study: 'Harbor light', revision: 'r1'},
  };
  const manifestPath = path.join(root, 'harbor-study.json');
  const bytes = JSON.stringify(manifest, null, 2);
  await fs.writeFile(manifestPath, bytes, {flag: 'wx'});
  return {manifestPath, bytes};
}

const geometry = page => page.evaluate(() => {
  const box = selector => {
    const rect = document.querySelector(selector).getBoundingClientRect();
    return {x:rect.x, y:rect.y, width:rect.width, height:rect.height, bottom:rect.bottom};
  };
  return {
    height: innerHeight, width: innerWidth, documentWidth: document.documentElement.scrollWidth,
    viewer: box('#cg-program'), source: box('#cg-source'), media: box('.library'),
    timeline: box('.timeline'), ruler: box('.cg-ruler'), pictureTrack: box('#timeline-track'),
    inspector: box('#desktop-inspector'),
  };
});

async function ready(page) {
  await page.waitForFunction(() => window.VideoToolsDesktop && window.CutgrainWorkbench && typeof config === 'object');
  await page.locator('#desktop-timeline-seek').waitFor();
}
function assertEditingArea(layout, label) {
  assert.ok(layout.documentWidth <= layout.width, label + ' cannot scroll sideways');
  assert.ok(layout.viewer.height >= 120, label + ' keeps the Program monitor on screen');
  assert.ok(layout.timeline.y < layout.height && layout.ruler.height >= 24 &&
    layout.ruler.y >= layout.timeline.y && layout.ruler.bottom <= layout.height,
    label + ' keeps the entire time ruler on screen');
  assert.ok(layout.pictureTrack.height > 0 && layout.pictureTrack.bottom <= layout.height,
    label + ' keeps the picture lane on screen');
}

async function shot(page, root, name) {
  await page.screenshot({path: path.join(root, name), animations: 'disabled', timeout: 10000});
}

async function main() {
  const [exe, root] = process.argv.slice(2).map(p => path.resolve(p));
  assert.ok(exe && root, 'Pass the candidate executable and a fresh QA directory');
  await fs.mkdir(root, {recursive: true});
  const fixture = await fixtures(root);
  const review = await startNative(exe, path.join(root, 'runtime'));
  const {page} = review;
  const pageErrors = [];
  page.on('pageerror', error => pageErrors.push(error.message));
  try {
    await ready(page);
    await page.setViewportSize({width:1360,height:820});
    await page.getByRole('button',{name:'Import media',exact:true}).first().waitFor();
    assert.equal(await page.locator('#cg-bin-list .cg-bin-row').count(),0);
    await shot(page, root, 'blank-window.png');
    await page.evaluate(p => window.VideoToolsDesktop.openProject(p), fixture.manifestPath);
    await page.waitForFunction(() => $('player').readyState >= HTMLMediaElement.HAVE_CURRENT_DATA);
    await page.evaluate(async file => {
      for (let attempt=0; attempt<12; attempt++) await window.VideoToolsDesktop.openProject(file);
    }, fixture.manifestPath);
    assert.equal(await page.locator('#canvas-size option[value=custom]').count(),1);
    assert.equal(await page.locator('#canvas-size').inputValue(),'custom');
    assert.match(await page.locator('#canvas-size option:checked').innerText(),/192.*108/);
    const start = await geometry(page);
    assertEditingArea(start, '1360 x 820');
    assert.ok(start.source.width > 150 && start.source.x < start.viewer.x,
      'Source and Program have separate monitors on desktop');
    const aligned = await page.evaluate(() => {
      const rail = document.querySelector('.cg-ruler').getBoundingClientRect();
      const last = $('timeline-track').lastElementChild.getBoundingClientRect();
      return Math.abs(last.right - rail.right) < 3 &&
        Math.abs(last.left - (rail.left + rail.width / 2)) < 3;
    });
    assert.ok(aligned, 'Equal clip blocks should share the ruler scale');
    await shot(page, root, 'studio-window.png');

    const sourceRows = page.locator('#cg-bin-list .cg-bin-row');
    assert.equal(await sourceRows.count(),2);
    const beforeSource = await page.evaluate(() => ({
      frame: $('desktop-timeline-seek').value, selection: selected, source: $('player').dataset.source,
    }));
    await sourceRows.nth(1).click();
    await page.waitForFunction(() => $('cg-source-name').textContent.includes('Western headland') &&
      $('cg-source-video').readyState >= HTMLMediaElement.HAVE_METADATA);
    const afterSource = await page.evaluate(() => ({
      frame: $('desktop-timeline-seek').value, selection: selected, source: $('player').dataset.source,
    }));
    assert.deepEqual(afterSource,beforeSource,'Opening a bin item must not seek or select a timeline clip');

    const divider = page.getByRole('separator',{name:'Timeline height'});
    await divider.press('ArrowUp');
    await page.waitForFunction(height => document.querySelector('.timeline').offsetHeight >= height + 12,
      Math.round(start.timeline.height));
    await divider.dblclick();
    await page.waitForFunction(height => Math.abs(document.querySelector('.timeline').offsetHeight - height) < 2,
      Math.round(start.timeline.height));

    const toggle = page.getByRole('button', {name:'Inspector', exact:true});
    await toggle.click();
    await page.waitForFunction(() => document.querySelector('.inspector').inert &&
      document.querySelector('.inspector').getBoundingClientRect().width <= 28);
    const closed = await geometry(page);
    assert.ok(closed.viewer.width > start.viewer.width + 140, 'Closing inspector should give space to preview');
    assert.ok(Math.abs(closed.timeline.y - start.timeline.y) < 2, 'The timeline must remain anchored');
    assert.ok(Math.abs(closed.media.width - start.media.width) < 2, 'The source rail must remain anchored');
    await shot(page, root, 'inspector-closed.png');

    await page.locator('#desktop-effects-button').click();
    await page.locator('#desktop-effects-index input').fill('transitions');
    await page.locator('#desktop-effects-index button').filter({hasText:'Transitions'}).click();
    assert.equal(await toggle.getAttribute('aria-pressed'), 'true');
    assert.ok(await page.locator('#clip-transition').evaluate(node => node === document.activeElement));
    await page.evaluate(() => scrollTo({top:0, behavior:'instant'}));
    const clipList = page.locator('.cg-clip-list');
    if (await clipList.getAttribute('open') === null) await clipList.locator('summary').click();
    const first = page.locator('.media-card').first();
    await first.scrollIntoViewIfNeeded();
    await page.mouse.move(3,3);
    await page.evaluate(async () => {
      let prior;
      let steady = 0;
      while (steady < 6) {
        await new Promise(resolve => requestAnimationFrame(resolve));
        const first = document.querySelector('.media-card');
        const rect = first.getBoundingClientRect();
        const current = [rect.x, rect.y, rect.width, scrollY].join();
        steady = prior === current ? steady + 1 : 0;
        prior = current;
      }
    });
    await first.hover();
    await page.locator('#desktop-clip-card').waitFor({state:'visible'});
    assert.match(await page.locator('#desktop-clip-card').innerText(), /Harbor.+192 × 108/s);
    await shot(page, root, 'clip-hover.png');

    const ruler = page.locator('.cg-ruler');
    const rulerBox = await ruler.boundingBox();
    await page.mouse.click(rulerBox.x + rulerBox.width * 72 / 120, rulerBox.y + rulerBox.height / 2);
    assert.equal(await page.locator('#timeline-track .timeline-clip').count(),2);
    await page.waitForFunction(() => selected === 1 && $('desktop-timeline-seek').value === '72' &&
      Math.abs($('player').currentTime - .2) < .055);
    await page.evaluate(async () => {
      for (const frame of [72,12,95,31,76,15,86,72]) {
        const input = $('desktop-timeline-seek');
        input.value = String(frame);
        input.dispatchEvent(new Event('input',{bubbles:true}));
        await new Promise(resolve => requestAnimationFrame(resolve));
      }
    });
    await page.waitForFunction(() => selected === 1 && $('player').readyState >= 2 &&
      Math.abs($('player').currentTime - .2) < .055);
    await page.evaluate(() => {
      window.savedRows = {
        media: document.querySelector('.media-card'), picture: document.querySelector('.timeline-clip'),
        bin: $('cg-bin-list').firstElementChild,
      };
    });
    await page.locator('.media-card').first().click();
    assert.ok(await page.evaluate(() => window.savedRows.media === document.querySelector('.media-card') &&
      window.savedRows.picture === document.querySelector('.timeline-clip') &&
      window.savedRows.bin === $('cg-bin-list').firstElementChild), 'Rendered clip and bin rows remain stable on selection');
    assert.equal(await page.locator('#desktop-timeline-seek').inputValue(), '0');

    await page.locator('#desktop-recipe-button').click();
    const draft = page.locator('#desktop-recipe-json');
    const recipe = JSON.parse(await draft.inputValue());
    assert.equal(recipe.clips[0].catalog_tag, 'look-a');
    assert.deepEqual(recipe.provenance, {study:'Harbor light', revision:'r1'});
    assert.equal(recipe.texts[0].end, 119 / 60);
    await draft.fill(JSON.stringify({...recipe, provenance:{...recipe.provenance, draft:true}},null,2));
    page.once('dialog', dialog => dialog.dismiss());
    assert.equal(await page.evaluate(() => window.VideoToolsDesktop.close()), true);
    assert.ok(await page.evaluate(() => window.VideoToolsRecipe.hasDraft()));
    page.once('dialog', dialog => dialog.dismiss());
    assert.equal(await page.evaluate(file => window.VideoToolsDesktop.openProject(file), fixture.manifestPath), false);
    await page.getByRole('button',{name:'Close project recipe'}).click();
    page.once('dialog', dialog => dialog.dismiss());
    await page.locator('#new-project').click();
    assert.equal(await page.locator('.media-card').count(),2);
    await page.locator('#desktop-recipe-button').click();
    assert.equal(JSON.parse(await draft.inputValue()).provenance.draft,true);
    await draft.fill('{not json');
    await page.keyboard.press('Control+s');
    await page.locator('.desktop-recipe-status.error').waitFor();
    assert.equal(await page.locator('#path-dialog').isVisible(), false);
    await page.locator('#desktop-recipe-validate').click();
    await page.locator('.desktop-recipe-status.error').waitFor();
    recipe.provenance.revision = 'r2';
    await draft.fill(JSON.stringify(recipe,null,2));
    await page.locator('#desktop-recipe-validate').click();
    await page.waitForFunction(() => document.querySelector('.desktop-recipe-status').textContent.startsWith('Valid project'));
    await shot(page, root, 'project-recipe.png');
    const copy = path.join(root, 'harbor copy.json');
    await page.locator('#desktop-recipe-path').fill(copy);
    await page.locator('#desktop-recipe-save').click();
    await page.getByRole('button', {name:'Open saved copy'}).waitFor();
    const knownBytes = await fs.readFile(copy, 'utf8');
    assert.equal(JSON.parse(knownBytes).provenance.revision, 'r2');
    assert.equal(await fs.readFile(fixture.manifestPath, 'utf8'), fixture.bytes);
    await page.locator('#desktop-recipe-save').click();
    await page.locator('.desktop-recipe-status.error').waitFor();
    assert.equal(await fs.readFile(copy, 'utf8'), knownBytes);
    await page.getByRole('button', {name:'Open saved copy'}).click();
    await page.locator('#desktop-recipe-dialog').waitFor({state:'hidden'});
    assert.equal(await page.evaluate(() => project().provenance.revision), 'r2');

    await page.setViewportSize({width:1024,height:690});
    await page.evaluate(() => scrollTo(0,0));
    const compact = await geometry(page);
    assertEditingArea(compact, '1024 x 690');
    assert.equal(compact.source.width,0,'Compact mode starts with Program visible');
    await page.locator('#cg-view-source').click();
    assert.equal(await page.locator('#cg-view-source').getAttribute('aria-pressed'),'true');
    assert.ok((await geometry(page)).source.width > 0);
    assert.equal((await geometry(page)).viewer.width,0);
    await page.locator('#cg-view-program').click();
    await shot(page, root, 'studio-compact.png');
    await page.setViewportSize({width:390,height:720});
    await page.evaluate(() => scrollTo(0,0));
    const narrow = await geometry(page);
    assertEditingArea(narrow, '390 x 720');
    await page.locator('#cg-toggle-bin').click();
    await page.locator('#cg-bin-list').waitFor();
    assert.equal(await page.locator('#cg-toggle-bin').getAttribute('aria-expanded'),'true');
    await page.locator('#cg-toggle-inspector').click();
    assert.equal(await page.locator('#cg-toggle-bin').getAttribute('aria-expanded'),'false');
    await page.locator('#cg-toggle-inspector').click();
    await page.locator('#desktop-effects-button').click();
    await page.locator('#desktop-effects-index input').fill('stock');
    await shot(page, root, 'narrow-effects.png');
    await page.keyboard.press('Escape');
    await page.locator('#desktop-effects-index').waitFor({state:'hidden'});
    await page.emulateMedia({reducedMotion:'reduce'});
    assert.equal(await page.locator('#editor').evaluate(el => getComputedStyle(el).transitionDuration), '0s');
    assert.deepEqual(pageErrors, []);
    const receipt = {geometry:{start,closed,compact,narrow}, passed:[
      'repeated custom-canvas project loads', 'visible ruler and picture lane at 1360, 1024 and 390 pixels',
      'independent Source and Program selection', 'compact monitor tabs and exclusive drawers',
      'anchored inspector toggle and keyboard timeline resizing', 'clip hover',
      'frame-addressed ruler scrub and rapid retargeting', 'stable clip and bin rows', 'project metadata and one-frame caption end',
      'unsaved recipe close and project-change guards', 'recipe syntax validation, no-clobber save and reopen', 'reduced motion'
    ]};
    await fs.writeFile(path.join(root,'native-layout.json'), JSON.stringify(receipt,null,2) + '\n');
    console.log(JSON.stringify(receipt));
  } catch (error) {
    await shot(page, root, 'failure.png').catch(() => {});
    await fs.writeFile(path.join(root,'failure.json'), JSON.stringify({error:error.message,stack:error.stack,pageErrors},null,2));
    throw error;
  } finally {
    await quitNative(review);
  }
}
main().catch(error => {
  console.error(String(error).replace(/#[A-Za-z0-9_-]+(?=(?: |$))/g,'#[session]'));
  process.exitCode = 1;
});
