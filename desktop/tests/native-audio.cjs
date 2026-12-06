'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const exec = require('node:util').promisify(require('node:child_process').execFile);
const {setTimeout: delay} = require('node:timers/promises');
const {startNative, quitNative} = require('./native-harness.cjs');

const windowsOpts = {windowsHide:true,timeout:15000};
const redact = value => String(value).replace(/(token=|#)[A-Za-z0-9_-]{18,}/g,'$1[session]');
const liveProject = page => page.evaluate(() => project());
const route = (page, name, request) => page.evaluate(([name,request]) =>
  window.VideoToolsDesktop.request('/api/' + name, request), [name,request]);
const sampleRate=24000;
const musicHz=200,voiceHz=740,sfxHz=1440;
const tone = (time,hz)=>Math.sin(2*Math.PI*hz*time);
function wav(seconds, signal) {
  const hz=48000, count=Math.round(seconds*hz), bytes=Buffer.alloc(44+count*2);
  bytes.write('RIFF',0); bytes.writeUInt32LE(bytes.length-8,4); bytes.write('WAVEfmt ',8);
  bytes.writeUInt32LE(16,16); bytes.writeUInt16LE(1,20); bytes.writeUInt16LE(1,22);
  bytes.writeUInt32LE(hz,24); bytes.writeUInt32LE(hz*2,28);
  bytes.writeUInt16LE(2,32); bytes.writeUInt16LE(16,34);
  bytes.write('data',36); bytes.writeUInt32LE(count*2,40);
  for(let n=0;n<count;n++) bytes.writeInt16LE(Math.round(32767*signal(n/hz)),44+n*2);
  return bytes;
}

async function fixtures(scratch) {
  const music=path.join(scratch,'Harbor pulses.wav'), voice=path.join(scratch,'Narration test.wav'),
    sfx=path.join(scratch,'Bell test.wav');
  await Promise.all([
    fs.writeFile(music,wav(9,t=>{
      const phase=Math.max(0,t-.25)%.5, beat=Math.floor(Math.max(0,t-.25)/.5);
      const kick=t<.25?0:(beat%4===0?.37:.27)*Math.exp(-phase*34)*tone(phase,80);
      return .16*tone(t,musicHz)+kick;
    })),
    fs.writeFile(voice,wav(1.2,t=>.5*tone(t,voiceHz))),
    fs.writeFile(sfx,wav(.6,t=>.34*tone(t,sfxHz))),
  ]);
  const shots=[['Harbor.png','0x3a7682','0x234f62',38],['Headland.png','0x766085','0x3c3069',142]];
  for(const [name,sky,sea,x] of shots){
    await exec('ffmpeg',['-v','error','-nostdin','-n','-f','lavfi','-i','color=c='+sky+':s=192x108:r=1:d=1',
      '-vf','drawbox=x=0:y=64:w=192:h=44:c='+sea+':t=fill,drawbox=x='+x+
        ':y=15:w=14:h=14:c=0xffc690:t=fill,drawbox=x=92:y=42:w=8:h=28:c=0xeedbc0:t=fill',
      '-frames:v','1','-threads','1',path.join(scratch,name)],windowsOpts);
  }
  const initial=path.join(scratch,'harbor-audio.json');
  await fs.writeFile(initial,JSON.stringify({
    version:1,canvas:{width:192,height:108,fps:24,fit:'contain'},
    clips:shots.map(([name])=>({path:name,duration:4,transition:{type:'cut'}})),
    music:{path:path.basename(music),start:0,volume:1,loop:false,duck:false,fade_in:0,fade_out:0},
    export:{filename:'harbor-ducked.mp4',quality:20,codec:'h264',audio_bitrate:192}
  },null,2));
  return {initial,voice,sfx};
}

async function useJob(page,selector){
  const reply=page.waitForResponse(resp=>new URL(resp.url()).pathname==='/api/start' && resp.request().method()==='POST');
  await page.locator(selector).click();
  const response=await reply, body=await response.json();
  if(!response.ok()) throw new Error(body.error||'Cutgrain rejected the job');
  for(let attempts=0;attempts<150;attempts++){
    const job=await route(page,'job?id='+encodeURIComponent(body.id));
    if(job.status==='complete') return job.result;
    if(job.status==='failed'||job.status==='cancelled') throw new Error(job.status+': '+job.error);
    await delay(200);
  }
  throw new Error('The local job exceeded the 30 second fixture budget.');
}
async function seekControl(page,selector,seconds){
  await page.locator(selector).evaluate((element,value)=>{
    element.value=String(value);
    element.dispatchEvent(new Event('input',{bubbles:true}));
  },seconds);
}
async function probe(file){
  const {stdout}=await exec('ffprobe',['-v','error','-count_frames','-show_streams','-of','json',file],windowsOpts);
  const streams=JSON.parse(stdout).streams, video=streams.find(item=>item.codec_type==='video'),
    audio=streams.find(item=>item.codec_type==='audio');
  return {frames:Number(video.nb_read_frames),width:video.width,height:video.height,audioCodec:audio.codec_name};
}
async function amplitudes(file,start,hz){
  const seconds=.25;
  const {stdout}=await exec('ffmpeg',['-v','error','-nostdin','-ss',String(start),'-i',file,
    '-t',String(seconds),'-vn','-ac','1','-ar',String(sampleRate),'-f','s16le','pipe:1'],
  {...windowsOpts,encoding:'buffer'});
  assert.equal(stdout.length, seconds*sampleRate*2);
  return Object.fromEntries(hz.map(frequency=>{
    let real=0,imag=0;
    for(let n=0;n<stdout.length/2;n++){
      const sample=stdout.readInt16LE(n*2)/32768,theta=2*Math.PI*frequency*n/sampleRate;
      real+=sample*Math.cos(theta); imag-=sample*Math.sin(theta);
    }
    return [frequency,2*Math.hypot(real,imag)/(seconds*sampleRate)];
  }));
}

async function main(){
  const scratch=path.resolve(process.argv[2]);
  const exe=path.resolve(process.argv[3]||path.join(__dirname,'../../.local/desktop/cutgrain.exe'));
  await fs.mkdir(scratch,{recursive:true});
  const fixture=await fixtures(scratch), review=await startNative(exe,scratch,fixture.initial), {page}=review;
  const checks=[],errors=[];
  page.setDefaultTimeout(15500);
  page.on('pageerror',error=>errors.push(redact(error.message)));
  const capture=async (filename)=>page.screenshot({path:path.join(scratch,filename),animations:'disabled'});
  const click=selector=>page.locator(selector).click();
  const fill=(selector,value)=>page.locator(selector).fill(String(value));
  const openPanel=async name=>{
    const dismiss=page.locator('#cg-hide-activity');
    if (await dismiss.isVisible()) await dismiss.click();
    const tab=page.locator('#cg-tab-'+name);
    if (!await tab.isVisible()) await click('#cg-toggle-inspector');
    await tab.click();
  };
  try{
    await page.locator('#desktop-effects-button').waitFor();
    await page.waitForFunction(()=>!!projectPath && clips.length===2 && !!music);
    await openPanel('review');
    await click('#rhythm-review > summary');
    const analysis=await useJob(page,'#rhythm-analyze');
    await page.locator('#rhythm-result').waitFor();
    assert.ok(analysis.onsets.length>=5,'Measure the supplied transient pulse track');
    assert.ok(analysis.hierarchy.events.length>=5,'Expose musical events for seeking');
    checks.push('Analyzed the soundtrack and exposed rhythmic event lanes');
    await click('#rhythm-grid-settings > summary');
    await fill('#rhythm-bpm',120); await fill('#rhythm-downbeat',.25);
    const custom=await useJob(page,'#rhythm-grid-apply');
    await page.locator('#rhythm-result').waitFor();
    assert.deepEqual((await liveProject(page)).rhythm_grid,{bpm:120,downbeat:.25,beats_per_bar:4});
    await page.locator('#rhythm-kind').selectOption('beat');
    await seekControl(page,'#rhythm-seek',1.125);
    await click('#rhythm-next');
    const next=await page.locator('#rhythm-seek').evaluate(element=>Number(element.value));
    assert.ok(Math.abs(next-1.25)<.045,'Next Beat should land on the user-defined 120 BPM grid');
    const playedBefore=await page.locator('#rhythm-audio').evaluate(audio=>audio.currentTime);
    await click('#rhythm-play');
    await page.waitForFunction(before=>!$('rhythm-audio').paused && $('rhythm-audio').currentTime>before+.13,playedBefore);
    await click('#rhythm-play');
    assert.equal(await page.locator('#rhythm-audio').evaluate(audio=>audio.paused),true);
    await page.locator('#rhythm-chart').evaluate(chart=>chart.scrollIntoView({block:'center',behavior:'instant'}));
    await capture('rhythm-waveform.png');
    checks.push('Applied a manual beat grid, sought to the next beat, and played the audition');
    await seekControl(page,'#rhythm-seek',4);
    await page.locator('#rhythm-cue-action').selectOption('cut');
    await fill('#rhythm-marker-label','Harbor cut'); await click('#rhythm-add-marker');
    const auditResponse=page.waitForResponse(resp=>new URL(resp.url()).pathname==='/api/rhythm-audit');
    await click('#rhythm-run-audit');
    const audit=await (await auditResponse).json();
    await page.waitForFunction(()=>$('rhythm-audit-summary').textContent.includes('1 of 1 cues met'));
    assert.equal(audit.cues[0].target_frame,96);
    assert.equal(audit.cues[0].ok,true);
    await page.locator('#rhythm-chart').scrollIntoViewIfNeeded();
    await capture('rhythm-audit.png');
    checks.push('Created a cut cue at frame 96 and confirmed its timing in the visible audit');

    await openPanel('audio');
    await click('#paste-sound');
    await fill('#dialog-paths',[fixture.voice,fixture.sfx].join('\n'));
    await click('#dialog-submit');
    const voice=page.locator('#sound-list [data-sound="0"]'), sfx=page.locator('#sound-list [data-sound="1"]');
    await voice.waitFor();
    await voice.locator('[data-sound-key=role]').selectOption('voice');
    await voice.locator('[data-sound-key=start]').fill('2');
    await voice.locator('[data-sound-key=duration]').fill('1.1');
    await sfx.locator('[data-sound-key=start]').fill('4');
    await sfx.locator('[data-sound-key=duration]').fill('0.5');
    await page.locator('#music-duck').check();
    await openPanel('layers');
    await click('#import-captions');
    await fill('#dialog-paths','1\n00:00:01,000 --> 00:00:03,000\nFollow the coastline.');
    await page.locator('#caption-style').selectOption('pixel');
    await click('#dialog-submit');
    await page.locator('#text-list textarea').waitFor();
    const project=await liveProject(page);
    const trackTiming=p=>p.audio_tracks.map(({role,start,duration})=>[role,start,duration]);
    assert.equal(project.music.duck,true);
    assert.deepEqual(trackTiming(project),[['voice',2,1.1],['sfx',4,.5]]);
    assert.equal(project.texts[0].font_face,'pixel-mono');
    assert.equal(project.texts[0].text,'Follow the coastline.');
    assert.deepEqual([project.texts[0].start,project.texts[0].end],[1,3]);
    checks.push('Added timed narration and bell sound, enabled music ducking, and imported a styled SRT cue');

    await openPanel('review');
    const range=await useJob(page,'#preview-marker');
    assert.equal(range.review.marker.label,'Harbor cut');
    assert.deepEqual([range.selection.start_frame,range.selection.end_frame],[60,180]);
    await page.waitForFunction(()=>!$('range-playback').hidden&&!$('range-seek').disabled);
    assert.equal(await page.locator('#range-frame-number').textContent(),'f60');
    await click('#range-next-frame');
    await page.waitForFunction(()=>$('range-frame-number').textContent==='f61');
    await click('#range-focal-guides');
    assert.equal(await page.locator('#range-focal-guides').getAttribute('aria-pressed'),'true');
    await capture('marker-range.png');
    await openPanel('review');
    await fill('#range-start',1.5); await fill('#range-end',3.5);
    const explicit=await useJob(page,'#preview-range');
    assert.deepEqual([explicit.selection.start_frame,explicit.selection.end_frame],[36,84]);
    const explicitProbe=await probe(explicit.files[0]);
    assert.equal(explicitProbe.frames,48); assert.equal(explicitProbe.audioCodec,'aac');
    checks.push('Rendered and stepped the marker preview, then decoded the 48-frame explicit range with audio');

    const bundle=path.join(scratch,'Harbor audio saved');
    await click('#save-project'); await fill('#dialog-paths',bundle); await click('#dialog-submit');
    await page.waitForFunction(expected => projectPath?.replaceAll('\\', '/') === expected,
      path.join(bundle,'project.json').replaceAll('\\', '/'));
    const disk=JSON.parse(await fs.readFile(path.join(bundle,'project.json'),'utf8')), reloaded=await liveProject(page);
    assert.equal(disk.music.duck,true); assert.deepEqual(disk.rhythm_grid,project.rhythm_grid);
    assert.deepEqual(reloaded.markers,project.markers); assert.deepEqual(trackTiming(reloaded),trackTiming(project));
    assert.equal(reloaded.texts[0].font_face,'pixel-mono'); assert.equal(reloaded.music.duck,true);

    await openPanel('export');
    const ducked=await useJob(page,'#export-button');
    await page.waitForFunction(()=>$('job-title').textContent==='Complete');
    await openPanel('audio');
    await page.locator('#music-duck').uncheck();
    await openPanel('export');
    await fill('#export-name','harbor-reference.mp4');
    const reference=await useJob(page,'#export-button');
    await page.waitForFunction(()=>$('job-title').textContent==='Complete');
    const duckedProbe=await probe(ducked.files[0]);
    assert.equal(duckedProbe.frames,192); assert.equal(duckedProbe.audioCodec,'aac');
    const beforeVoice=await amplitudes(ducked.files[0],.68,[musicHz,voiceHz]);
    const duringVoice=await amplitudes(ducked.files[0],2.42,[musicHz,voiceHz]);
    const referenceVoice=await amplitudes(reference.files[0],2.42,[musicHz,voiceHz]);
    const duringSfx=await amplitudes(ducked.files[0],4.15,[musicHz,sfxHz]);
    const referenceSfx=await amplitudes(reference.files[0],4.15,[musicHz,sfxHz]);
    const duckRatio=duringVoice[musicHz]/referenceVoice[musicHz];
    const sfxMusicRatio=duringSfx[musicHz]/referenceSfx[musicHz];
    assert.ok(beforeVoice[musicHz]>.08 && beforeVoice[voiceHz]<.02);
    assert.ok(duringVoice[voiceHz]>.30 && duringVoice[voiceHz]/referenceVoice[voiceHz]>.85);
    assert.ok(duckRatio<.62,'Narration attenuated the soundtrack');
    assert.ok(duringSfx[sfxHz]>.20 && sfxMusicRatio>.9 && sfxMusicRatio<1.1,'SFX is present without triggering narration ducking');
    assert.deepEqual(errors,[]);
    checks.push('Saved and reopened a portable bundle, then verified sample-level ducking and audible SFX in two AAC exports');
    const receipt={checks,pulse:{onsets:analysis.onsets.length,events:analysis.hierarchy.events.length,
      manualOnsets:custom.onsets.length,bpm:120,nextBeat:next},audit:{label:audit.cues[0].label,
      targetFrame:audit.cues[0].target_frame,met:audit.cues[0].ok},range:{marker:range.selection,explicit:explicitProbe},
      caption:{text:project.texts[0].text,face:project.texts[0].font_face},export:duckedProbe,
      decodedAudio:{duckRatio,sfxMusicRatio,beforeVoice,duringVoice,referenceVoice,duringSfx,referenceSfx},pageErrorCount:errors.length};
    await fs.writeFile(path.join(scratch,'native-audio.json'),JSON.stringify(receipt,null,2)+'\n');
    console.log(JSON.stringify(receipt));
  }catch(error){
    await capture('failure.png').catch(()=>{});
    await fs.writeFile(path.join(scratch,'failure.json'),JSON.stringify({error:redact(error.message),checks,errors},null,2));
    throw error;
  }finally{await quitNative(review);}
}
main().catch(error=>{console.error(redact(error.stack));process.exitCode=1;});
