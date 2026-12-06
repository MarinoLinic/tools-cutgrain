'use strict';
const fs = require('node:fs/promises');
const path = require('node:path');
const assert = require('node:assert/strict');
const {setTimeout: delay} = require('node:timers/promises');
const {startNative, quitNative} = require('./native-harness.cjs');

async function fixtures(root, source) {
  const values = [];
  for (const [i, fps, count] of [[0, 24, 4], [1, 60, 12], [2, 30, 18]]) {
    const value = {version:1,canvas:{width:192,height:108,fps,fit:'contain'},
      clips:Array.from({length:count}, (_, id) => ({path:source,duration:.5,start:.1,
        transition:{type:'cut'},name:'Shot ' + (id + 1)})),
      overlays:[
        {path:source,start:.08,end:.92,source_start:.1,width:.36,x:.05,y:.08,name:'First inset'},
        {path:source,start:.54,end:1.75,source_start:.18,width:.29,x:.95,y:.12,name:'Second inset'}
      ],
      texts:[{text:i ? 'Western headland' : 'Harbor study',start:.1,end:.8,y:.83,size:15}],
      provenance:{fixture:i}};
    if (i === 2) {
      for (let layer = 0; layer < 16; layer++) {
        const start = 2.05 + layer * .36;
        value.overlays.push({path:source,start,end:start + .32,width:.33,name:'Review layer ' + (layer + 1)});
      }
    }
    const file = path.join(root,'soak-edit-'+i+'.json');
    await fs.writeFile(file,JSON.stringify(value),{flag:'wx'});
    values.push({file,fps,count});
  }
  return values;
}

async function sample(cdp, collect) {
  if (collect) await cdp.send('HeapProfiler.collectGarbage');
  const heap = await cdp.send('Runtime.getHeapUsage');
  const dom = await cdp.send('Memory.getDOMCounters');
  return {heapMiB:+(heap.usedSize/1048576).toFixed(2), documents:dom.documents,
    nodes:dom.nodes,listeners:dom.jsEventListeners};
}

async function main() {
  const [exe, source, root, minutesValue] = process.argv.slice(2);
  const minutes = Number(minutesValue);
  assert.ok(exe && source && root && minutes >= .25 && minutes <= 110,
    'Pass the candidate executable, a tiny source, a new QA directory and 0.25–110 minutes');
  const work = path.resolve(root);
  await fs.mkdir(work,{recursive:true});
  const edits = await fixtures(work,path.resolve(source));
  const review = await startNative(path.resolve(exe),path.join(work,'runtime'));
  const {page} = review;
  const cdp = await review.context.newCDPSession(page);
  const errors = [];
  page.on('pageerror', err => errors.push(err.message));
  const started = Date.now();
  const expectedEnd = started + minutes * 60_000;
  const receipt = {pid:review.app.pid,startedUtc:new Date(started).toISOString(),targetMinutes:minutes,cycles:0,previews:0,
    layeredPasses:0,
    checkpoints:[],complete:false};
  const json = path.join(work,'soak.json');
  try {
    await page.waitForFunction(() => window.VideoToolsDesktop && typeof config === 'object');
    while (Date.now() < expectedEnd || receipt.cycles === 0) {
      const cycle = receipt.cycles;
      const edit = edits[cycle % edits.length];
      await page.evaluate(file => window.VideoToolsDesktop.openProject(file), edit.file);
      const disclosure = page.locator('.cg-clip-list');
      if (await disclosure.getAttribute('open') === null) await disclosure.locator('summary').click();
      const bin = page.locator('#cg-bin-list .cg-bin-row');
      assert.equal(await bin.count(),1);
      await bin.first().click();
      const result = await page.evaluate(async data => {
        const seek = $('desktop-timeline-seek');
        const resetFrame = Number(seek.value);
        const first = $('media-list').firstElementChild;
        const picture = $('timeline-track').firstElementChild;
        const source = $('cg-bin-list').firstElementChild;
        for (let i=0; i<data.count; i++) {
          const index = (i * 3 + 1) % data.count;
          $('media-list').children[index].click();
        }
        seek.value = String(data.fps);
        seek.dispatchEvent(new Event('input',{bubbles:true}));
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        return {resetFrame, selected, fps:canvas.fps, rowCount:$('media-list').children.length,
          provenance:project().provenance.fixture,
          customOptions:$('canvas-size').querySelectorAll('option[value=custom]').length,
          stable:first === $('media-list').firstElementChild && picture === $('timeline-track').firstElementChild &&
            source === $('cg-bin-list').firstElementChild};
      }, edit);
      assert.equal(result.resetFrame,0);
      assert.equal(result.selected,2);
      assert.equal(result.fps,edit.fps);
      assert.equal(result.rowCount,edit.count);
      assert.equal(result.provenance,cycle%edits.length);
      assert.equal(result.stable,true);
      assert.equal(result.customOptions,1, 'Custom canvas options must not accumulate');
      receipt.customCanvasOptions = result.customOptions;
      const activeLayers = await page.evaluate(async () => {
        const workbench = window.CutgrainWorkbench;
        const counts = [];
        for (const seconds of [.66, 1.25, 1.92]) {
          workbench.seek(Math.round(seconds * canvas.fps));
          await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
          const active = [...document.querySelectorAll('#asset-preview video')];
          counts.push({actual: active.length, muted: active.every(node => node.muted && node.paused)});
        }
        return counts;
      });
      assert.deepEqual(activeLayers.map(item => item.actual), [2, 1, 0]);
      assert.ok(activeLayers.every(item => item.muted));
      receipt.layeredPasses++;
      if (edit.count === 18) {
        const scroll = await page.evaluate(async () => {
          const viewport = document.querySelector('.desktop-timeline-viewport');
          const captions = document.querySelector('.cg-label-scroll');
          viewport.scrollTop = Math.min(120, viewport.scrollHeight - viewport.clientHeight);
          await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
          return [viewport.scrollTop, captions.scrollTop];
        });
        assert.ok(scroll[0] > 0 && Math.abs(scroll[0] - scroll[1]) <= 1, 'Layer labels must follow vertical scrolling');
      }

      await page.locator('#desktop-effects-button').click();
      await page.getByRole('searchbox',{name:'Find effects or controls'}).fill('shutter');
      assert.ok(await page.locator('#desktop-effects-index button').filter({hasText:'Directional shutter'}).count() >= 1);
      await page.getByRole('button',{name:'Close effects',exact:true}).click();
      await page.locator('#convert-tab').click();
      await page.locator('#convert-kind').selectOption('audio');
      assert.ok(await page.locator('#convert-effects').evaluate(node => node.closest('details').hidden));
      await page.locator('#convert-kind').selectOption('convert');
      assert.ok(!(await page.locator('#convert-effects').evaluate(node => node.closest('details').hidden)));
      await page.locator('#edit-tab').click();

      if (cycle % 11 === 0) {
        const requested = page.waitForResponse(response=>new URL(response.url()).pathname === '/api/start');
        await page.locator('#preview-button').click();
        const response = await requested;
        assert.ok(response.ok());
        await page.waitForFunction(() => !currentJob && $('player').dataset.rendered &&
          $('player').readyState >= HTMLMediaElement.HAVE_METADATA);
        assert.ok(await page.evaluate(() => $('player').duration >= 1.99));
        receipt.previews++;
        const dismiss = page.locator('#cg-hide-activity');
        if (await dismiss.isVisible()) await dismiss.click();
      }

      receipt.cycles++;
      assert.deepEqual(errors,[]);
      if (cycle % 5 === 0 || Date.now() >= expectedEnd) {
        const stats = await sample(cdp,true);
        const elapsedMinutes = +((Date.now()-started)/60000).toFixed(2);
        receipt.checkpoints.push({cycle,elapsedMinutes,...stats});
        await fs.writeFile(json,JSON.stringify(receipt,null,2)+'\n');
        console.log(JSON.stringify({cycle,elapsedMinutes,...stats}));
      }
      const remaining = expectedEnd - Date.now();
      if (remaining > 0) await delay(Math.min(12000,remaining));
    }
    receipt.conclusion = await sample(cdp,true);
    const first = receipt.checkpoints[0];
    assert.ok(receipt.conclusion.documents <= first.documents + 1, 'Document count grew across repeated edit loads');
    assert.ok(receipt.conclusion.heapMiB < Math.max(12,first.heapMiB * 3), 'Retained JS heap grew unexpectedly');
    assert.deepEqual(errors,[]);
    receipt.complete = true;
  } catch (error) {
    receipt.processExitBeforeCleanup = review.app.exitCode;
    receipt.error = error.message.replace(/#[A-Za-z0-9_-]+/g,'#[session]');
    await page.screenshot({path:path.join(work,'failure.png'),animations:'disabled'}).catch(()=>{});
    throw error;
  } finally {
    try {
      await quitNative(review);
      receipt.cleanExit = true;
    } finally {
      const end = Date.now();
      receipt.finishedUtc = new Date(end).toISOString();
      receipt.elapsedMinutes = +((end-started)/60000).toFixed(2);
      await fs.writeFile(json,JSON.stringify(receipt,null,2)+'\n');
    }
  }
}
main().catch(error => {
  console.error(String(error).replace(/#[A-Za-z0-9_-]+/g,'#[session]'));
  process.exitCode = 1;
});
