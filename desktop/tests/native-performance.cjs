'use strict';
const fs = require('node:fs/promises');
const path = require('node:path');
const assert = require('node:assert/strict');
const {setTimeout: delay} = require('node:timers/promises');
const {startNative, quitNative} = require('./native-harness.cjs');

const median = values => {
  const sorted = [...values].sort((a,b) => a-b);
  return sorted[Math.floor(sorted.length / 2)];
};

async function run(exe, scratch, recipe, baseline) {
  const app = await startNative(exe, scratch, undefined, baseline);
  const {page} = app;
  try {
    await page.waitForFunction(() => typeof config === 'object');
    let mediaRequests = 0;
    const cdp = await app.context.newCDPSession(page);
    await cdp.send('Network.enable');
    cdp.on('Network.requestWillBeSent', event => {
      if (new URL(event.request.url).pathname === '/media') mediaRequests++;
    });
    await page.evaluate(recipe => loadProject(recipe), recipe);
    await page.locator('.media-card').first().waitFor();
    await delay(800);
    const openMediaRequests = mediaRequests;
    const result = await page.evaluate(async () => {
      const library = $('media-list');
      const count = clips.length;
      const saved = library.children[0];
      let added = 0;
      const observer = new MutationObserver(list => { for (const change of list) added += change.addedNodes.length; });
      observer.observe(library, {childList:true});
      const timings = [];
      for (let i=0; i<24; i++) {
        const index = (i * 13 + 1) % count;
        const before = performance.now();
        selectClip(index);
        timings.push(performance.now()-before);
        await new Promise(resolve => setTimeout(resolve, 24));
      }
      observer.disconnect();
      return {measurements:timings, addedSourceRows:added,
        sameFirstRow:saved === library.children[0], selected, count};
    });
    assert.equal(result.selected, (23 * 13 + 1) % result.count);
    assert.equal(result.count,72);
    return {...result, openMediaRequests, selectionMediaRequests:mediaRequests-openMediaRequests};
  } finally { await quitNative(app); }
}

async function main() {
  const [exe, source, root] = process.argv.slice(2).map(p=>path.resolve(p));
  assert.ok(exe && source && root, 'Pass the candidate executable, a tiny source video and a new QA directory');
  await fs.mkdir(root, {recursive:true});
  const fixture = path.join(root,'repeat-project.json');
  const recipe = {version:1,canvas:{width:192,height:108,fps:30},
    clips:Array.from({length:72}, (_, i)=>({path:source,duration:.5,transition:{type:'cut'},name:'Shot '+(i+1)}))};
  await fs.writeFile(fixture,JSON.stringify(recipe),{flag:'wx'});
  const results = [];
  for (let i=0; i<6; i++) {
    const baseline = i%2 === 0;
    const label = (baseline?'baseline-':'desktop-') + Math.floor(i/2);
    const result = await run(exe,path.join(root,label),fixture,baseline);
    results.push({baseline,...result});
    console.log(JSON.stringify({profile:label,requests:result.openMediaRequests,rows:result.addedSourceRows,
      medianMs:median(result.measurements)}));
  }
  const summary = Object.fromEntries([['baseline',true],['desktop',false]].map(([label,baseline]) => {
    const values = results.filter(result=>result.baseline===baseline);
    return [label,{initialMediaRequests:values.map(item=>item.openMediaRequests),
      selectionMediaRequests:values.map(item=>item.selectionMediaRequests),
      addedSourceRows:values.map(item=>item.addedSourceRows),
      selectionMedianMs:median(values.flatMap(value=>value.measurements)),
      sameFirstRow:values.every(item=>item.sameFirstRow)}];
  }));
  assert.ok(summary.desktop.addedSourceRows.every(x=>x===0) && summary.desktop.sameFirstRow);
  assert.ok(median(summary.desktop.initialMediaRequests)<median(summary.baseline.initialMediaRequests));
  await fs.writeFile(path.join(root,'native-performance.json'),JSON.stringify({
    fixture:{clips:72,selectedPerRun:24,trialsPerUi:3,selectionIntervalMs:24},summary,results
  },null,2)+'\n');
}
main().catch(error => {
  console.error(String(error).replace(/#[A-Za-z0-9_-]+/g,'#[session]'));
  process.exitCode = 1;
});
