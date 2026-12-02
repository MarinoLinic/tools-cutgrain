'use strict';
const fs = require('node:fs/promises');
const path = require('node:path');
const crypto = require('node:crypto');
const {startNative, quitNative} = require('./native-harness.cjs');

function differences(expected, actual, at = '', result = []) {
  if (typeof expected === 'number' && typeof actual === 'number' && Math.abs(expected - actual) < 1e-8) return result;
  if (Object.is(expected, actual)) return result;
  if (expected && actual && typeof expected === 'object' && typeof actual === 'object') {
    for (const key of new Set([...Object.keys(expected), ...Object.keys(actual)])) {
      if (key === 'name' && expected[key] === undefined && typeof actual[key] === 'string') continue;
      differences(expected[key], actual[key], at + '/' + key, result);
    }
    return result;
  }
  result.push({field: at, expected, actual});
  return result;
}

async function main() {
  const [exe, input, parent] = process.argv.slice(2).map(p=>path.resolve(p));
  const baseline = JSON.parse(await fs.readFile(input, 'utf8'));
  const out = parent ? path.join(parent, 'native-projects.json') : path.resolve('native-projects.json');
  if (!exe || !input || !parent) throw new Error('Pass the candidate executable, prepared manifest audit and a fresh QA directory');
  const review = await startNative(exe, path.join(parent, 'runtime'));
  const {page} = review;
  const receipt = {opened:0,equal:0,changed_on_disk:[],failed:[],nonidentical:[], baseline_invalid:baseline.invalid_in_baseline.length};
  try {
    await page.waitForFunction(() => window.VideoToolsDesktop && typeof config === 'object');
    for (const [index, fixture] of baseline.projects.entries()) {
      try {
        const bytes = await fs.readFile(fixture.path);
        const hash = crypto.createHash('sha256').update(bytes).digest('hex');
        if (hash !== fixture.sha256) { receipt.changed_on_disk.push(fixture.name); continue; }
        const result = await page.evaluate(async file => {
          const success = await window.VideoToolsDesktop.openProject(file);
          if (!success) throw new Error('The project was not adopted');
          const draft = project();
          const validation = await api('validate', {project:draft});
          return {project:validation.project, duration:validation.duration};
        }, fixture.path);
        receipt.opened++;
        const diff = differences(fixture.validated, result.project);
        if (Math.abs(result.duration - fixture.seconds) > 1e-8) {
          diff.push({field:'duration',expected:fixture.seconds,actual:result.duration});
        }
        if (!diff.length) {
          receipt.equal++;
        } else {
          receipt.nonidentical.push({name:fixture.name,difference_count:diff.length,differences:diff.slice(0,20)});
        }
        const after = crypto.createHash('sha256').update(await fs.readFile(fixture.path)).digest('hex');
        if (after !== hash) receipt.changed_on_disk.push(fixture.name);
      } catch (error) {
        receipt.failed.push({name:fixture.name,error:error.message.replace(/#[A-Za-z0-9_-]+/g,'#[session]')});
      }
      if ((index + 1) % 10 === 0) console.log('Checked ' + (index + 1) + '/' + baseline.projects.length + ' manifests');
    }
    await fs.writeFile(out, JSON.stringify(receipt,null,2) + '\n');
    console.log(JSON.stringify({opened:receipt.opened,equal:receipt.equal,failed:receipt.failed.length,
      nonidentical:receipt.nonidentical.length,changed:receipt.changed_on_disk.length}));
    if (receipt.failed.length || receipt.nonidentical.length || receipt.changed_on_disk.length) process.exitCode = 1;
  } finally { await quitNative(review); }
}
main().catch(error => {
  console.error(String(error).replace(/#[A-Za-z0-9_-]+/g,'#[session]'));
  process.exitCode = 1;
});
