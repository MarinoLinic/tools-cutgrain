'use strict';

const assert = require('node:assert/strict');
const {createHash} = require('node:crypto');
const fs = require('node:fs/promises');
const net = require('node:net');
const path = require('node:path');
const {execFile, spawn} = require('node:child_process');
const {promisify} = require('node:util');
const {setTimeout: delay} = require('node:timers/promises');

const exec = promisify(execFile);
const {chromium} = require(process.env.VT_PLAYWRIGHT ||
  'playwright');
const redact = value => String(value).replace(/(#[A-Za-z0-9_-]{43}|token=[A-Za-z0-9_-]{43})/g, '[session]');

async function availablePort() {
  const listener = net.createServer();
  await new Promise((resolve, reject) => {
    listener.once('error', reject);
    listener.listen(0, '127.0.0.1', resolve);
  });
  const {port} = listener.address();
  await new Promise((resolve, reject) => listener.close(error => error ? reject(error) : resolve()));
  return port;
}

async function ps(script) {
  try {
    return (await exec('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', script],
      {windowsHide: true, timeout: 13000})).stdout.trim();
  } catch (error) {
    throw new Error(String(error.stderr || error.message).trim());
  }
}

async function descendants(pid) {
  const json = await ps("Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,Name | ConvertTo-Json -Compress");
  const rows = JSON.parse(json);
  const owned = new Set([pid]);
  for (let size = 0; size !== owned.size;) {
    size = owned.size;
    rows.filter(row => owned.has(row.ParentProcessId)).forEach(row => owned.add(row.ProcessId));
  }
  return rows.filter(row => row.ProcessId !== pid && owned.has(row.ProcessId));
}

async function waitGone(processes) {
  const pids = [...new Set(processes.map(row => row.ProcessId))];
  if (!pids.length) return;
  const remaining = await ps(`$processes=@(${pids.join(',')}); for($i=0;$i -lt 40;$i++) { $alive=@(Get-Process -Id $processes -ErrorAction SilentlyContinue); if (!$alive.Count) { exit 0 }; Start-Sleep -Milliseconds 125 }; $alive | Select-Object -ExpandProperty Id`);
  assert.equal(remaining, '', 'Only the review window and its owned child processes must exit');
}

async function closeWindow(pid) {
  const title = await ps(`$ErrorActionPreference='Stop'
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class NativeShellAcceptance {
 [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
 [DllImport("user32.dll", SetLastError=true)] public static extern bool PostMessageW(IntPtr hwnd,uint msg,IntPtr wp,IntPtr lp);
}
'@
$app=Get-Process -Id ${pid}; $hwnd=$app.MainWindowHandle; $owner=[uint32]0
if ($app.MainWindowTitle -ne 'Cutgrain' -or !$hwnd) { throw 'Review window not found for owned PID' }
[NativeShellAcceptance]::GetWindowThreadProcessId($hwnd,[ref]$owner) | Out-Null
if ($owner -ne ${pid}) { throw 'Review window changed owner' }
if (![NativeShellAcceptance]::PostMessageW($hwnd,0x10,[IntPtr]::Zero,[IntPtr]::Zero)) { throw 'Could not post WM_CLOSE' }
$app.MainWindowTitle`);
  assert.equal(title, 'Cutgrain');
}

async function pickerAction(appPid, title, value) {
  const command = Buffer.from(JSON.stringify({appPid, title, value}), 'utf8').toString('base64');
  const result = await ps(String.raw`$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
Add-Type -TypeDefinition @'
using System;
using System.Text;
using System.Runtime.InteropServices;
public static class PickerAcceptance {
 delegate bool Enumerate(IntPtr hwnd,IntPtr extra);
 [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr root,Enumerate each,IntPtr data);
 [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd,out uint pid);
 [DllImport("user32.dll")] static extern int GetDlgCtrlID(IntPtr hwnd);
 [DllImport("user32.dll")] static extern IntPtr GetParent(IntPtr hwnd);
 [DllImport("user32.dll")] static extern bool IsWindowEnabled(IntPtr hwnd);
 [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr hwnd);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr hwnd,StringBuilder buf,int size);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern IntPtr SendMessageTimeout(IntPtr hwnd,uint msg,IntPtr wp,string lp,uint flags,uint timeout,out IntPtr result);
 [DllImport("user32.dll")] public static extern bool PostMessageW(IntPtr hwnd,uint msg,IntPtr wp,IntPtr lp);
 public static IntPtr Find(IntPtr root,uint owner,int[] ids,string kind) {
  IntPtr found=IntPtr.Zero;
  EnumChildWindows(root, delegate(IntPtr hwnd,IntPtr unused) {
   uint pid; GetWindowThreadProcessId(hwnd,out pid);
   if(pid != owner || !IsWindowEnabled(hwnd) || !IsWindowVisible(hwnd)) return true;
   StringBuilder name=new StringBuilder(128); GetClassName(hwnd,name,name.Capacity);
   if(!String.Equals(kind,name.ToString(),StringComparison.OrdinalIgnoreCase)) return true;
   bool match=Array.IndexOf(ids,GetDlgCtrlID(hwnd)) >= 0;
   if(!match && kind == "Edit") {
    for(IntPtr parent=GetParent(hwnd);parent != IntPtr.Zero && parent != root;parent=GetParent(parent)) {
     if(GetDlgCtrlID(parent)==1148) {match=true;break;}
    }
   }
   if(!match) return true;
   found=hwnd; return false;
  },IntPtr.Zero);
  return found;
 }
 public static string Describe(IntPtr root,uint owner) {
  StringBuilder report=new StringBuilder();
  EnumChildWindows(root, delegate(IntPtr hwnd,IntPtr unused) {
   uint pid; GetWindowThreadProcessId(hwnd,out pid);
   if(pid != owner || !IsWindowVisible(hwnd)) return true;
   StringBuilder type=new StringBuilder(128); GetClassName(hwnd,type,type.Capacity);
   string name=type.ToString();
   if(name.IndexOf("Edit",StringComparison.OrdinalIgnoreCase)>=0 || name.IndexOf("Combo",StringComparison.OrdinalIgnoreCase)>=0)
    report.Append(name).Append(':').Append(GetDlgCtrlID(hwnd)).Append(" parent:").Append(GetDlgCtrlID(GetParent(hwnd))).Append(' ');
   return true;
  },IntPtr.Zero);
  return report.ToString();
 }
 public static bool SetText(IntPtr hwnd, string value) {
  IntPtr result;
  return SendMessageTimeout(hwnd,0x000c,IntPtr.Zero,value,0x0002,2500,out result) != IntPtr.Zero && result != IntPtr.Zero;
 }
 public static bool StillVisible(IntPtr hwnd,uint owner) {
  uint pid; GetWindowThreadProcessId(hwnd,out pid);
  return pid == owner && IsWindowVisible(hwnd);
 }
}
'@
$command=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('${command}')) | ConvertFrom-Json
$ui=[Windows.Automation.AutomationElement]
$ct=[Windows.Automation.ControlType]
$scope=[Windows.Automation.TreeScope]
$root=$ui::RootElement
$window=$null
for ($attempt=0; !$window -and $attempt -lt 24; $attempt++) {
  $rows=@(Get-CimInstance Win32_Process -Property ProcessId,ParentProcessId,Name)
  $owned=@([int]$command.appPid)
  do {
    $previous=$owned.Count
    $owned=@($owned+@($rows | Where-Object { $owned -contains $_.ParentProcessId } | Select-Object -ExpandProperty ProcessId) | Sort-Object -Unique)
  } while ($owned.Count -gt $previous)
  $pickers=@(foreach ($process in $rows | Where-Object { $owned -contains $_.ProcessId -and $_.Name -match '^python' }) {
    $current=Get-CimInstance Win32_Process -Filter ('ProcessId=' + $process.ProcessId) -Property ProcessId,CommandLine
    if ($current.CommandLine -match '[\\/]scripts[\\/]pick\.py') { $current }
  })
  foreach ($picker in $pickers) {
    $title=[Windows.Automation.PropertyCondition]::new($ui::NameProperty,[string]$command.title)
    $owner=[Windows.Automation.PropertyCondition]::new($ui::ProcessIdProperty,[int]$picker.ProcessId)
    $windowType=[Windows.Automation.PropertyCondition]::new($ui::ControlTypeProperty,$ct::Window)
    $window=$root.FindFirst($scope::Children,[Windows.Automation.AndCondition]::new($title,$owner,$windowType))
    if ($window) { break }
  }
  if (!$window) { Start-Sleep -Milliseconds 100 }
}
if (!$window -or !$window.Current.NativeWindowHandle) { throw 'No exact picker window owned by the review process' }
$pickerPid=$window.Current.ProcessId
$hwnd=[IntPtr]$window.Current.NativeWindowHandle
$buttonType=[Windows.Automation.PropertyCondition]::new($ui::ControlTypeProperty,$ct::Button)
$editType=[Windows.Automation.PropertyCondition]::new($ui::ControlTypeProperty,$ct::Edit)
$desired=[string[]]@('Open','Select Folder','OK')
$desiredId='1'
if ($null -eq $command.value) { $desired=[string[]]@('Cancel'); $desiredId='2' }
$button=$null
$nativeButton=[IntPtr]::Zero
for ($attempt=0; !$button -and !$nativeButton.ToInt64() -and $attempt -lt 12; $attempt++) {
  $buttons=@($window.FindAll($scope::Descendants,$buttonType))
  $button=@($buttons | Where-Object { $_.Current.IsEnabled -and ($desired -contains ($_.Current.Name -replace '&','') -or $_.Current.AutomationId -eq $desiredId) } | Select-Object -First 1)[0]
  if (!$button) { $nativeButton=[PickerAcceptance]::Find($hwnd,$pickerPid,[int[]]@([int]$desiredId),'Button') }
  if (!$button -and !$nativeButton.ToInt64()) { Start-Sleep -Milliseconds 125 }
}
if (!$button -and !$nativeButton.ToInt64()) { throw ('Owned picker action unavailable: ' + (($buttons | ForEach-Object {$_.Current.Name}) -join ', ')) }
if ($null -ne $command.value) {
  $edit=$null
  $nativeEdit=[IntPtr]::Zero
  $walker=[Windows.Automation.TreeWalker]::RawViewWalker
  for ($attempt=0; !$edit -and !$nativeEdit.ToInt64() -and $attempt -lt 12; $attempt++) {
    $edits=@($window.FindAll($scope::Descendants,$editType))
    $edit=@($edits | Where-Object {
      $parent=$walker.GetParent($_)
      $_.Current.IsEnabled -and ($_.Current.AutomationId -in ('1001','1152') -or $_.Current.Name -match '^(File name|Folder):?\s*$' -or $parent.Current.AutomationId -eq '1148')
    } | Select-Object -First 1)[0]
    if (!$edit) { $nativeEdit=[PickerAcceptance]::Find($hwnd,$pickerPid,[int[]]@(1001,1152),'Edit') }
    if (!$edit -and !$nativeEdit.ToInt64()) { Start-Sleep -Milliseconds 125 }
  }
  if ($edit) {
    if ($edit.Current.ProcessId -ne $pickerPid) { throw 'Picker filename field changed owner' }
    $pattern=$edit.GetCurrentPattern([Windows.Automation.ValuePattern]::Pattern)
    $pattern.SetValue([string]$command.value)
    if ($pattern.Current.Value -ne $command.value) { throw 'Path did not reach the owned picker filename field' }
  } else {
    if (!$nativeEdit.ToInt64() -or ![PickerAcceptance]::SetText($nativeEdit,[string]$command.value)) {
      $ids=($edits | ForEach-Object { $_.Current.AutomationId }) -join ', '
      throw ('Owned picker filename field unavailable. UI Automation IDs: '+$ids+'. Win32 controls: '+[PickerAcceptance]::Describe($hwnd,$pickerPid))
    }
  }
}
if ($button) {
  if ($button.Current.ProcessId -ne $pickerPid) { throw 'Picker button changed owners' }
  $button.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke()
} elseif (![PickerAcceptance]::PostMessageW($hwnd,0x0111,[IntPtr][int]$desiredId,$nativeButton)) { throw 'Could not invoke scoped picker action' }
if ($null -ne $command.value -and $command.title -eq 'Choose export folder') {
  # In folder mode, entering the full path can navigate into that directory. The
  # same verified dialog then requires one additional confirmation.
  Start-Sleep -Milliseconds 650
  if ([PickerAcceptance]::StillVisible($hwnd,$pickerPid)) {
    $receipt=[PickerAcceptance]::Find($hwnd,$pickerPid,[int[]]@(1),'Button')
    if (!$receipt.ToInt64() -or ![PickerAcceptance]::PostMessageW($hwnd,0x0111,[IntPtr]1,$receipt)) { throw 'Could not confirm the selected directory in the same picker' }
  }
}

[pscustomobject]@{title=$command.title;pid=$pickerPid;accepted=($null -ne $command.value)} | ConvertTo-Json -Compress`);
  return JSON.parse(result);
}

async function startNative(exe, scratch) {
  const port = await availablePort();
  const artifactsDir = path.join(scratch, 'playwright');
  await fs.mkdir(artifactsDir, {recursive: true});
  const app = spawn(exe, ['--review-full', scratch, String(port)], {stdio: ['ignore', 'ignore', 'pipe']});
  let errors = '';
  app.stderr.on('data', chunk => { errors = (errors + chunk).slice(-6000); });
  const ended = new Promise(resolve => {
    app.once('exit', (code, signal) => resolve({code, signal}));
    app.once('error', error => resolve({error: error.message}));
  });
  let browser;
  try {
    const endpoint = 'http://127.0.0.1:' + port;
    const deadline = Date.now() + 20000;
    while (Date.now() < deadline) {
      assert.equal(app.exitCode, null, redact(errors));
      try {
        const probe = await fetch(endpoint + '/json/version', {signal: AbortSignal.timeout(600)});
        if (probe.ok) {
          browser = await chromium.connectOverCDP(endpoint, {timeout: 3000, artifactsDir, isLocal: true});
          break;
        }
      } catch { }
      await delay(120);
    }
    assert.ok(browser, 'The owned WebView2 review target did not appear');
    const context = browser.contexts()[0];
    const page = context.pages()[0] || await context.waitForEvent('page', {timeout: 8000});
    await page.waitForFunction(() => window.VideoToolsDesktop && $('convert-format').options.length);
    assert.equal(new URL(page.url()).hostname, '127.0.0.1');
    const pageErrors = [];
    page.on('pageerror', error => pageErrors.push(redact(error.message)));
    return {app, ended, browser, page, pageErrors, port};
  } catch (error) {
    await browser?.close().catch(() => {});
    if (app.exitCode === null && app.pid) {
      app.kill();
      await Promise.race([ended, delay(5000, null, {ref: false})]);
    }
    throw new Error(redact(error.message + ' ' + errors));
  }
}

const mediaOptions = {windowsHide: true, timeout: 15000, maxBuffer: 2 * 1024 * 1024};

async function makeFixtures(root) {
  const input = path.join(root, 'Two-tone test.mp4');
  const long = path.join(root, 'Cancellation test.mp4');
  await exec('ffmpeg', ['-hide_banner', '-loglevel', 'error', '-nostdin',
    '-f', 'lavfi', '-i', "color=c=0xe05020:s=192x108:r=24:d=4,drawbox=x=0:y=0:w=iw:h=ih:c=0x204030:t=fill:enable='gte(t,2)'",
    '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=2',
    '-f', 'lavfi', '-i', 'sine=frequency=880:sample_rate=48000:duration=2',
    '-filter_complex', '[1:a][2:a]concat=n=2:v=0:a=1[a]', '-map', '0:v', '-map', '[a]',
    '-c:v', 'libx264', '-threads', '1', '-pix_fmt', 'yuv420p', '-c:a', 'aac', input], mediaOptions);
  await exec('ffmpeg', ['-hide_banner', '-loglevel', 'error', '-nostdin',
    '-f', 'lavfi', '-i', 'testsrc2=size=192x108:rate=24:duration=36',
    '-an', '-c:v', 'libx264', '-preset', 'ultrafast', '-threads', '1', long], mediaOptions);
  return {input, long};
}

async function pastePath(page, button, file) {
  await page.locator(button).click();
  await page.locator('#dialog-paths').fill(file);
  await page.locator('#dialog-submit').click();
  await page.locator('#path-dialog').waitFor({state: 'hidden', timeout: 7000});
}

async function usePicker(page, app, button, title, value) {
  const [response, action] = await Promise.all([
    page.waitForResponse(response => new URL(response.url()).pathname === '/api/pick' &&
      response.request().method() === 'POST', {timeout: 14000}),
    (async () => {
      await page.locator(button).click();
      return pickerAction(app.pid, title, value);
    })(),
  ]);
  const receipt = await response.json();
  assert.ok(response.ok(), receipt.error);
  if (value) assert.deepEqual(receipt.paths.map(path.normalize), [path.normalize(value)]);
  else assert.deepEqual(receipt.paths, []);
  return action;
}

async function startConversion(page, output) {
  await page.locator('#convert-output').fill(output);
  const posted = page.waitForResponse(response => new URL(response.url()).pathname === '/api/start' &&
    response.request().method() === 'POST');
  await page.locator('#convert-button').click();
  const response = await posted;
  const body = await response.json();
  assert.ok(response.ok() && body.id, body.error);
  return {id: body.id, request: response.request().postDataJSON()};
}

const job = (page, id) => page.evaluate(id => window.VideoToolsDesktop.request('/api/job?id=' + id), id);
async function jobResult(page, id, desired = 'complete') {
  for (let attempt = 0; attempt < 120; attempt++) {
    const state = await job(page, id);
    if (state.status === desired) return state.result || state;
    assert.ok(['queued', 'running'].includes(state.status), `Job ${state.status}: ${state.error}`);
    await delay(150);
  }
  throw new Error('Conversion did not reach ' + desired);
}

async function probe(file) {
  return JSON.parse((await exec('ffprobe', ['-v', 'error', '-show_streams', '-show_format', '-of', 'json', file], mediaOptions)).stdout);
}

async function centerRgb(file, time) {
  const {stdout} = await exec('ffmpeg', ['-hide_banner', '-loglevel', 'error', '-nostdin', '-ss', String(time),
    '-i', file, '-an', '-vf', 'crop=2:2,format=rgb24', '-frames:v', '1', '-threads', '1', '-f', 'rawvideo', '-'],
  {...mediaOptions, encoding: 'buffer'});
  assert.equal(stdout.length, 12);
  return [...stdout.subarray(0, 3)];
}

async function toneAt(file) {
  const {stdout} = await exec('ffmpeg', ['-hide_banner', '-loglevel', 'error', '-nostdin', '-ss', '0.2',
    '-i', file, '-t', '0.4', '-ac', '1', '-ar', '48000', '-f', 's16le', '-'],
  {...mediaOptions, encoding: 'buffer'});
  let rises = 0;
  let prior = 0;
  let max = 0;
  for (let offset = 0; offset < stdout.length; offset += 2) {
    const sample = stdout.readInt16LE(offset);
    if (prior <= 0 && sample > 0) rises++;
    max = Math.max(max, Math.abs(sample));
    prior = sample;
  }
  assert.ok(max > 500, 'Exported audio must have a measurable waveform');
  return rises / (stdout.length / 2 / 48000);
}

async function chooseVideo(page, values) {
  await page.locator('#convert-kind').selectOption('convert');
  for (const [field, value] of Object.entries(values)) {
    const input = page.locator('#convert-' + field);
    if (['start', 'end', 'speed'].includes(field)) await input.fill(String(value));
    else await input.selectOption(String(value));
  }
}

async function openActivity(page) {
  const activity = page.locator('#cg-activity-toggle');
  await activity.waitFor();
  if (await activity.getAttribute('aria-expanded') === 'false') await activity.click();
}

async function runningConversion(page, app, file, output) {
  await pastePath(page, '#paste-convert', file);
  await chooseVideo(page, {format: 'mp4', codec: 'h265', size: 'landscape-1080', quality: '18',
    speed: '1', start: 0, end: ''});
  const request = await startConversion(page, output);
  await openActivity(page);
  await page.locator('#cancel-job').waitFor();
  const children = await descendants(app.pid);
  assert.ok(children.some(row => row.Name.toLowerCase() === 'ffmpeg.exe'), 'The conversion must enter its encoder');
  assert.equal((await job(page, request.id)).status, 'running');
  assert.ok(!children.some(row => /^(chrome|msedge|brave|firefox)\.exe$/i.test(row.Name)));
  return {...request, children};
}

async function expectExit(review, children) {
  const exit = await Promise.race([review.ended, delay(10000, null, {ref: false})]);
  assert.equal(exit?.code, 0, 'The native app should exit normally');
  await waitGone(children);
  assert.deepEqual(review.pageErrors, []);
}

async function cleanup(review) {
  if (!review) return;
  if (review.app.exitCode === null) {
    review.app.kill();
    await Promise.race([review.ended, delay(6000, null, {ref: false})]);
  }
  await review.browser.close().catch(() => {});
}

async function fileDigest(file) {
  return createHash('sha256').update(await fs.readFile(file)).digest('hex');
}

async function captureConverter(page, file) {
  await page.evaluate(() => window.scrollTo({top: 0, behavior: 'instant'}));
  await page.screenshot({path: file, animations: 'disabled'});
}

async function run(exe, root) {
  await fs.mkdir(root, {recursive: false});
  const {input, long} = await makeFixtures(root);
  const phase = {buildSha256: await fileDigest(exe)};
  let review;
  try {
    review = await startNative(exe, path.join(root, 'ordinary'));
    let {app, page} = review;
    await page.locator('#convert-tab').click();
    await pastePath(page, '#paste-convert', input);
    assert.match(await page.locator('#convert-source').innerText(), /Two-tone test\.mp4/);
    await chooseVideo(page, {format: 'webm', codec: 'vp9', size: 'square-480', quality: '26',
      speed: '2', start: 0.5, end: 2.5});
    await page.locator('#converter details summary').click();
    await page.locator('#convert-effects [data-fx=preset]').selectOption('mono');
    const output = path.join(root, 'trimmed-monochrome.webm');
    const videoRequest = await startConversion(page, output);
    assert.equal(videoRequest.request.options.effects.preset, 'mono');
    await jobResult(page, videoRequest.id);
    const video = await probe(output);
    const stream = video.streams.find(stream => stream.codec_type === 'video');
    assert.deepEqual([stream.codec_name, stream.width, stream.height], ['vp9', 480, 480]);
    assert.equal(video.streams.find(stream => stream.codec_type === 'audio').codec_name, 'opus');
    const duration = Number(video.format.duration);
    assert.ok(Math.abs(duration - 1) < 0.1, 'Trim and 2× speed must produce about one second');
    const first = await centerRgb(output, 0.2);
    const later = await centerRgb(output, 0.9);
    for (const pixel of [first, later]) assert.ok(Math.max(...pixel) - Math.min(...pixel) <= 3, 'Monochrome changed decoded channels');
    assert.ok(first[0] - later[0] > 30, 'Trim keeps samples on both sides of the source change');
    phase.video = {codec: stream.codec_name, audioCodec: 'opus', resolution: [stream.width, stream.height], duration, first, later};

    const downloadLink = page.getByRole('link', {name: 'Download file'});
    await openActivity(page);
    await downloadLink.waitFor();
    const event = page.waitForEvent('download', {timeout: 9000});
    await downloadLink.click();
    const download = await event;
    const dest = path.join(root, 'download.webm');
    assert.equal(download.suggestedFilename(), path.basename(output));
    await download.saveAs(dest);
    assert.equal(await fileDigest(dest), await fileDigest(output));
    phase.download = {suggestedFilename: download.suggestedFilename(), bytes: (await fs.stat(dest)).size, sha256: await fileDigest(dest)};
    await captureConverter(page, path.join(root, 'converter-video.png'));
    if (await page.locator('#cg-hide-activity').isVisible()) await page.locator('#cg-hide-activity').click();

    await page.locator('#convert-kind').selectOption('audio');
    const videoEffects = page.locator('#converter details').filter({has: page.locator('#convert-effects')});
    await videoEffects.waitFor({state: 'hidden'});
    await page.locator('#convert-format').selectOption('wav');
    await page.locator('#convert-start').fill('2');
    await page.locator('#convert-end').fill('3.25');
    const audioOutput = path.join(root, 'trimmed-audio.wav');
    const audioJob = await startConversion(page, audioOutput);
    await jobResult(page, audioJob.id);
    const audio = await probe(audioOutput);
    assert.deepEqual(audio.streams.map(stream => stream.codec_type), ['audio']);
    assert.equal(audio.streams[0].codec_name, 'pcm_s16le');
    assert.ok(Math.abs(Number(audio.format.duration) - 1.25) < 0.02);
    const frequency = await toneAt(audioOutput);
    assert.ok(Math.abs(frequency - 880) < 10, 'Audio trim must keep the second source tone');
    phase.audio = {codec: audio.streams[0].codec_name, duration: Number(audio.format.duration), frequency};
    await captureConverter(page, path.join(root, 'converter-audio.png'));
    if (await page.locator('#cg-hide-activity').isVisible()) await page.locator('#cg-hide-activity').click();

    const canceledFile = path.join(root, 'button-canceled.mp4');
    const running = await runningConversion(page, app, long, canceledFile);
    assert.equal(running.request.options.effects.preset, 'mono', 'Returning to video retains its look');
    await page.locator('#cancel-job').click();
    await jobResult(page, running.id, 'cancelled');
    await assert.rejects(fs.stat(canceledFile), {code: 'ENOENT'});
    await waitGone(running.children.filter(row => /ffmpeg\.exe/i.test(row.Name)));
    phase.cancel = 'Canceled a running FFmpeg encoder in the Converter. No output published.';
    const ordinaryChildren = await descendants(app.pid);
    await closeWindow(app.pid);
    await expectExit(review, ordinaryChildren);
    phase.ordinaryClose = {code: 0, exited: ordinaryChildren.map(row => row.Name)};
    await cleanup(review);
    review = await startNative(exe, path.join(root, 'confirm-close'));
    ({app, page} = review);

    await page.locator('details.cg-import-more > summary').click();
    const importDialog = await usePicker(page, app, '#add-media', 'Add photos and videos', input);
    await page.locator('details.cg-clip-list > summary').click();
    await page.locator('#media-list').getByText(path.basename(input), {exact: true}).waitFor();
    phase.pickers = {selectedMedia: importDialog};
    await page.evaluate(() => window.scrollTo({top: 0, behavior: 'instant'}));
    await page.screenshot({path: path.join(root, 'picker-import.png'), animations: 'disabled'});
    const exportFolder = path.join(root, 'chosen export folder');
    await fs.mkdir(exportFolder);
    await page.locator('#cg-open-export').click();
    const folderDialog = await usePicker(page, app, '#choose-folder', 'Choose export folder', exportFolder);
    await page.waitForFunction(folder => $('export-folder').value.replaceAll('\\', '/') === folder,
      exportFolder.replaceAll('\\', '/'));
    const canceledDialog = await usePicker(page, app, '#choose-folder', 'Choose export folder', null);
    assert.equal(path.normalize(await page.locator('#export-folder').inputValue()), exportFolder);
    phase.pickers.selectedFolder = folderDialog;
    phase.pickers.canceledWithoutChangingFolder = canceledDialog;
    await page.locator('#convert-tab').click();
    const closeFile = path.join(root, 'window-canceled.mp4');
    const closeJob = await runningConversion(page, app, long, closeFile);
    const reject = page.waitForEvent('dialog', {timeout: 5000});
    await closeWindow(app.pid);
    const rejected = await reject;
    assert.equal(rejected.type(), 'confirm');
    assert.match(rejected.message(), /cancel the running export/i);
    await rejected.dismiss();
    assert.equal(app.exitCode, null);
    assert.equal((await job(page, closeJob.id)).status, 'running');
    const prompts = [];
    page.on('dialog', async dialog => { prompts.push(dialog.message()); await dialog.accept(); });
    await closeWindow(app.pid);
    await expectExit(review, closeJob.children);
    assert.equal(prompts.length, 2);
    assert.match(prompts[0], /cancel the running export/i);
    assert.match(prompts[1], /unsaved(?: project)? edits/i);
    await assert.rejects(fs.stat(closeFile), {code: 'ENOENT'});
    phase.guardedClose = {rejectionKeptEncoderRunning: true, acceptedPrompts: prompts, code: 0,
      exited: closeJob.children.map(row => row.Name)};
    await fs.writeFile(path.join(root, 'native-shell.json'), JSON.stringify(phase, null, 2) + '\n');
    console.log(JSON.stringify(phase));
  } catch (error) {
    await review?.page.screenshot({path: path.join(root, 'failure.png'), timeout: 2500}).catch(() => {});
    await fs.writeFile(path.join(root, 'failure.json'), JSON.stringify({error: redact(error.message), phase}, null, 2) + '\n');
    throw error;
  } finally {
    await cleanup(review);
  }
}

const [exe, root] = process.argv.slice(2);
if (!exe || !root) throw new Error('Usage: node tests/native-shell.cjs <review exe> <fresh scratch folder>');
run(path.resolve(exe), path.resolve(root)).catch(error => {
  console.error(redact(error.stack));
  process.exitCode = 1;
});
