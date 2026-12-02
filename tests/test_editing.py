import os
import tempfile
"""Reference-style capabilities checked through actual encodes and decoded samples."""
import copy
import json
import subprocess
import unittest
import uuid
import importlib.util
import threading
from unittest.mock import patch
from pathlib import Path
from PIL import Image
from video_tools import engine
from video_tools.editing import pauses, pause_project, audio_cuts, captions
from video_tools.model import validate
from video_tools.bundle import save_bundle


class EditingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work=Path(os.environ.get("VT_TEST_DIR", tempfile.gettempdir())) / "video-tools-editing"/uuid.uuid4().hex[:10]
        cls.work.mkdir(parents=True)
        cls.black=cls.work/'black.png'; Image.new('RGB',(160,100),'black').save(cls.black)
        cls.red=cls.work/'red.png'; Image.new('RGB',(40,40),'red').save(cls.red)
        cls.mask=cls.work/'mask.png'; im=Image.new('L',(40,40),0)
        for x in range(20):
            for y in range(40): im.putpixel((x,y),255)
        im.save(cls.mask)
        cls.chart=cls.work/'chart.png';im=Image.new('RGB',(160,100),'red')
        for x in range(80,160):
            for y in range(100):im.putpixel((x,y),(0,0,255))
        im.save(cls.chart)
        cls.voice=cls.work/'voice.wav'
        cls.source=cls.work/'pauses.mp4'
        subprocess.run([engine.executable('ffmpeg'),'-v','error','-f','lavfi','-i','color=c=black:s=160x100:r=30:d=3',
                        '-f','lavfi','-i',"sine=frequency=440:duration=3:sample_rate=48000",'-af',"volume='if(between(t,1,2),0,1)':eval=frame",
                        '-c:v','libx264','-threads','2','-c:a','aac','-shortest',str(cls.source)],check=True,capture_output=True)
        engine.audio(cls.source,cls.voice)

    def project(self):
        return {'canvas':{'width':160,'height':100,'fps':30},'clips':[{'path':str(self.black),'duration':3,'transition':{'type':'cut'}}]}

    def frame(self,source,at):
        b=subprocess.check_output([engine.executable('ffmpeg'),'-v','error','-ss',str(at),'-i',str(source),'-frames:v','1','-f','rawvideo','-pix_fmt','rgb24','-threads','1','-'])
        return Image.frombytes('RGB',(160,100),b)

    def test_motion_crop_and_mask_pixels(self):
        p=self.project();p['overlays']=[{'path':str(self.red),'mask':str(self.mask),'width':.25,'y':.5,
          'keyframes':[{'time':0,'x':0},{'time':3,'x':1}]}]
        out=self.work/'mask-move.mp4';engine.render(p,out)
        early=self.frame(out,.1);late=self.frame(out,2.8)
        self.assertGreater(early.getpixel((8,50))[0],200)
        self.assertLess(early.getpixel((35,50))[0],20)
        self.assertLess(late.getpixel((8,50))[0],20)
        self.assertGreater(late.getpixel((120,50))[0],180)
        p=self.project();p['clips'][0].update(path=str(self.chart),crop={'x':.5,'width':.5},
          keyframes=[{'time':0,'zoom':1},{'time':3,'zoom':2,'ease':'smooth'}])
        out=self.work/'crop-zoom.mp4';engine.render(p,out)
        self.assertGreater(self.frame(out,2).getpixel((80,50))[2],200)

    def test_animated_width_rotation_fade_chroma(self):
        green=self.work/'green.png';im=Image.new('RGB',(40,40),'#00ff00');im.paste('red',(10,10,30,30));im.save(green)
        p=self.project();p['overlays']=[{'path':str(green),'width':.4,'x':.5,'y':.5,'chroma':{'color':'#00ff00'},
          'fade_in':.3,'fade_out':.3,'keyframes':[{'time':0,'width':.3,'rotation':0},{'time':3,'width':.6,'rotation':90}]}]
        out=self.work/'rotate.mp4';engine.render(p,out)
        rgb=self.frame(out,1.5).getpixel((80,50));self.assertGreater(rgb[0],180);self.assertLess(rgb[1],30)
        p=self.project();p['clips'][0].update(path=str(self.chart),effects={'blur':1.2,'sharpen':.3,'rgb_split':3})
        engine.render(p,self.work/'blur-sharpen-split.mp4')

    def test_pause_plan_and_synced_render(self):
        r=pauses(self.source,threshold=-40,minimum=.4,padding=.12)
        self.assertEqual(len(r['silences']),1);self.assertEqual(len(r['keep']),2)
        self.assertAlmostEqual(r['removed_seconds'],.76,delta=.08)
        p=pause_project(r,width=160,height=100);out=self.work/'tight.mp4';result=engine.render(p,out)
        self.assertAlmostEqual(result['duration'],r['duration'],delta=.08)
        audio=audio_cuts(r,self.work/'tight.wav')
        self.assertAlmostEqual(audio['duration'],r['duration'],delta=.01)
        self.assertTrue(self.source.exists())

    def test_anchored_audio_cuts_preserve_gaps_and_accept_second_take(self):
        import wave

        second = self.work / "second-take.wav"
        subprocess.run([engine.executable("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                        "sine=frequency=1200:duration=1:sample_rate=48000", str(second)],
                       check=True, capture_output=True)
        first_start = 1 / 48000
        take = {"segments": [
            {"path": self.voice.name, "start": first_start, "source_start": .25, "duration": .25},
            {"path": second.name, "start": .5, "source_start": .4, "duration": .3, "volume": .5,
             "audio": {"preset": "impulse-thin-voice", "fade_in": .01}},
        ], "duration": 1.2}
        output = self.work / "anchored.wav"
        audio_cuts(take, output, base=self.work)
        with wave.open(str(output)) as merged:
            self.assertEqual((merged.getnchannels(), merged.getframerate(), merged.getnframes()), (2, 48000, 57600))
            self.assertEqual(merged.readframes(1), b"\x00" * 4)
        self.assertGreater(self.rms(output, .05, .2), .04)
        self.assertLess(self.rms(output, .28, .48), .0001)
        self.assertGreater(self.rms(output, .55, .75), .02)
        self.assertLess(self.rms(output, .82, 1.18), .0001)
        take["segments"][1]["start"] = .2
        with self.assertRaisesRegex(ValueError, "overlaps"):
            audio_cuts(take, self.work / "overlap.wav", base=self.work)
        take["segments"][1]["crossfade"] = "equal-power"
        crossed = self.work / "crossfaded.wav"
        audio_cuts(take, crossed, base=self.work)
        with wave.open(str(crossed)) as merged:
            self.assertEqual(merged.getnframes(), 57600)
        self.assertGreater(self.rms(crossed, .21, .24), .04)
        self.assertGreater(self.rms(crossed, .27, .46), .02)
        self.assertLess(self.rms(crossed, .52, .58), .0001)

    def rms(self,source,start,end):
        import array,math
        b=subprocess.check_output([engine.executable('ffmpeg'),'-v','error','-ss',str(start),'-i',str(source),'-t',str(end-start),'-vn','-ac','1','-ar','48000','-f','f32le','-'])
        values=array.array('f');values.frombytes(b)
        return math.sqrt(sum(x*x for x in values)/len(values))

    def test_timed_audio_and_ducking(self):
        p=self.project();p['audio_tracks']=[{'path':str(self.voice),'start':1,'source_start':0,'duration':.5,'role':'sfx'}]
        out=self.work/'timed.mp4';engine.render(p,out)
        self.assertLess(self.rms(out,.1,.4),.001)
        self.assertGreater(self.rms(out,1.1,1.4),.04)
        self.assertLess(self.rms(out,2.1,2.4),.001)
        p=self.project();p['audio_tracks']=[{'path':str(self.voice),'start':.2,'duration':2.5,'role':'voice','audio':{'preset':'voice','fade_in':.02,'fade_out':.02}}]
        p['music']={'path':str(self.voice),'volume':.5,'duck':True}
        out=self.work/'ducked.mp4';engine.render(p,out)
        self.assertAlmostEqual(engine.media_duration(engine.probe(out)),3,delta=.05)
        # Compare to an otherwise identical unducked mix, using different frequencies to isolate music.
        music=self.work/'music.wav'
        subprocess.run([engine.executable('ffmpeg'),'-v','error','-f','lavfi','-i','sine=frequency=1200:duration=3:sample_rate=48000',str(music)],check=True,capture_output=True)
        p['music']['path']=str(music);p['audio_tracks'][0]['volume']=0
        out=self.work/'music-only.mp4';engine.render(p,out)
        self.assertGreater(self.rms(out,.5,.8),.025)
        def tone_level(path,start):
            import array,math
            b=subprocess.check_output([engine.executable('ffmpeg'),'-v','error','-ss',str(start),'-i',str(path),'-t','0.2','-vn','-ac','1','-ar','48000','-f','f32le','-'])
            samples=array.array('f');samples.frombytes(b)
            return abs(sum(x*complex(math.cos(2*math.pi*1200*i/48000),math.sin(2*math.pi*1200*i/48000)) for i,x in enumerate(samples)))/len(samples)
        p['audio_tracks'][0]['volume']=1
        ducked=self.work/'spectral-duck.mp4';engine.render(p,ducked)
        p['music']['duck']=False
        plain=self.work/'spectral-plain.mp4';engine.render(p,plain)
        self.assertLess(tone_level(ducked,.6),tone_level(plain,.6)*.7)
        self.assertGreater(tone_level(ducked,1.8),tone_level(plain,1.8)*.8)

    def test_bundle_and_validation_roundtrip(self):
        p=self.project();p['audio_tracks']=[{'path':str(self.voice),'duration':1}]
        p['overlays']=[{'path':str(self.red),'mask':str(self.mask),'keyframes':[{'time':0,'x':0},{'time':2,'x':1}]}]
        folder=self.work/'bundle';save_bundle(p,folder)
        raw=json.loads((folder/'project.json').read_text())
        self.assertTrue(raw['overlays'][0]['mask'].startswith('assets/'))
        self.assertTrue(raw['audio_tracks'][0]['path'].startswith('assets/'))
        self.assertEqual(len(validate(raw,folder)['audio_tracks']),1)
        for field,value in [('keyframes',[{'time':1},{'time':0}]),('crop',{'width':.8,'x':.5})]:
            bad=self.project();bad['clips'][0][field]=value
            with self.assertRaises(ValueError):validate(bad)

    def test_caption_import_and_endpoint_timing(self):
        cues=captions('1\n00:00:00,100 --> 00:00:01,000\nHello <b>world</b>\n\n2\n00:00:01,000 --> 00:00:02,000\nNext line')
        self.assertEqual(cues[0]['text'],'Hello world');self.assertEqual(cues[1]['start'],1)
        p=self.project();p['texts']=cues;p['texts'][0].update(fade_in=.1,fade_out=.1,x=.2)
        engine.render(p,self.work/'captions.mp4')
        with self.assertRaises(ValueError):captions('No timing')

    def test_offscreen_entries_exits_and_variable_time(self):
        # Full-canvas width is the old edge case: alignment x alone cannot move it.
        for direction in ('left','right','top','bottom'):
            p=self.project();p['clips'][0]['duration']=2
            p['overlays']=[{'path':str(self.red),'width':1,'x':.5,'y':.5,
                            'entrance':{'type':direction,'duration':.4,'ease':'fast'},
                            'exit':{'type':direction,'duration':.4,'ease':'smooth'}}]
            out=self.work/f'fly-{direction}.mp4';engine.render(p,out)
            self.assertLess(self.frame(out,0).getpixel((80,50))[0],20)
            self.assertGreater(self.frame(out,1).getpixel((80,50))[0],200)
            self.assertLess(self.frame(out,1.966).getpixel((80,50))[0],20)
        for seconds in (.2,.8):
            p=self.project();p['clips'][0]['duration']=2
            p['overlays']=[{'path':str(self.red),'width':1,'exit':{'type':'left','duration':seconds,'ease':'linear'}}]
            out=self.work/f'exit-{seconds}.mp4';engine.render(p,out)
            self.assertEqual(self.frame(out,1.6).getpixel((120,50))[0]>150,seconds==.2)
        p=self.project();p['overlays']=[{'path':str(self.red),'exit':{'type':'left','duration':.48}}]
        self.assertAlmostEqual(validate(p)['overlays'][0]['exit']['duration'],14/30)
        p['overlays'][0]['entrance']={'type':'right','duration':2.8}
        with self.assertRaisesRegex(ValueError,'overlap'):validate(p)

    def test_directional_push_easing_and_audio_duration(self):
        for direction in ('left','right','up','down'):
            for ease in ('linear','fast'):
                p=self.project();p['clips']=[{'path':str(self.red),'duration':1.2,'transition':{'type':'push'+direction,'duration':.4,'ease':ease}},
                    {'path':str(self.chart),'crop':{'x':.5,'width':.5},'duration':1.2,'transition':{'type':'cut'}}]
                out=self.work/f'push-{direction}-{ease}.mp4';r=engine.render(p,out)
                self.assertAlmostEqual(r['duration'],2,delta=.04)
                # At 25% of transition, cubic fast-middle has moved 6.25%, linear 25%.
                point={'left':(140,50),'right':(20,50),'up':(80,87),'down':(80,12)}[direction]
                rgb=self.frame(out,.9).getpixel(point)
                self.assertEqual(rgb[0]>rgb[2],ease=='fast', (direction,ease,rgb))
                rgb=self.frame(out,1.4).getpixel((80,50));self.assertGreater(rgb[2],200)

    def test_impulse_transitions_decode_and_land_on_incoming_clip(self):
        for kind in ("impulse-light-leak", "impulse-wrapped-zoom"):
            with self.subTest(kind=kind):
                project = self.project()
                project["clips"] = [
                    {"path": str(self.chart), "duration": 1.2, "transition": {"type": kind, "duration": .4}},
                    {"path": str(self.black), "duration": 1.2, "transition": {"type": "cut"}},
                ]
                output = self.work / f"{kind}.mp4"
                result = engine.render(project, output)
                self.assertAlmostEqual(result["duration"], 2, delta=.04)
                self.assertGreater(self.frame(output, .6).getpixel((20, 50))[0], 200)
                self.assertLess(max(self.frame(output, 1.3).getpixel((20, 50))), 15)
                if kind == "impulse-light-leak":
                    peak = self.frame(output, 1).getpixel((36, 25))
                    self.assertGreater(peak[1], 90)
                    self.assertGreater(peak[1], peak[2])
                else:
                    peak = self.frame(output, 1).getpixel((8, 50))
                    self.assertGreater(peak[2], 170)
                    self.assertLess(peak[0], 45)

    def test_impulse_reveal_and_outline_fade_render_at_requested_frames(self):
        from video_tools.recipes import apply_recipe

        project = self.project()
        title = {"text": "IMPULSE NOTE", "start": .2, "end": 2.5, "size": 14, "y": .68}
        project["texts"] = [apply_recipe(title, "texts", "impulse-outro-type", {"duration": 1.2})]
        project["annotations"] = [{"points": [[.15, .2], [.85, .2]], "start": .3, "end": 2,
                                    "draw_duration": 0, "fade_in": .6, "fade_out": .2, "stroke": .02}]
        output = self.work / "impulse-reveal.mp4"
        engine.render(project, output)
        self.assertLess(self.frame(output, .34).getpixel((80, 20))[0], 30)
        self.assertGreater(self.frame(output, .94).getpixel((80, 20))[0], 200)
        self.assertLess(self.frame(output, 2.1).getpixel((80, 20))[0], 20)
        partial = self.frame(output, .7)
        full = self.frame(output, 1.6)
        self.assertIsNotNone(partial.crop((0, 53, 72, 82)).point(lambda v: 255 if v > 180 else 0).getbbox())
        self.assertIsNone(partial.crop((85, 53, 160, 82)).point(lambda v: 255 if v > 180 else 0).getbbox())
        self.assertIsNotNone(full.crop((85, 53, 160, 82)).point(lambda v: 255 if v > 180 else 0).getbbox())

    def test_keyframe_canvas_offset_and_ease_validation(self):
        p=self.project();p['overlays']=[{'path':str(self.red),'width':1,'keyframes':[
            {'time':0,'offset_x':0,'ease':'ease-in'},{'time':1,'offset_x':-1,'ease':'hold'},{'time':3,'offset_x':-1}]}]
        out=self.work/'offset-exit.mp4';engine.render(p,out)
        self.assertGreater(self.frame(out,.1).getpixel((80,50))[0],200)
        self.assertLess(self.frame(out,1.1).getpixel((80,50))[0],20)
        p['overlays'][0]['keyframes'][0]['ease']='unknown'
        with self.assertRaises(ValueError):validate(p)

    def test_freeze_then_resume_and_timed_outlines(self):
        source=self.work/'moving-source.mp4'
        subprocess.run([engine.executable('ffmpeg'),'-v','error','-f','lavfi','-i','testsrc2=size=160x100:rate=30:duration=2',
                        '-c:v','libx264','-threads','2','-pix_fmt','yuv420p',str(source)],check=True,capture_output=True)
        p=self.project();p['clips']=[{'path':str(source),'freeze_at':.5,'duration':1.5,'transition':{'type':'cut'}},
                                    {'path':str(source),'start':.5,'duration':1,'transition':{'type':'cut'}}]
        out=self.work/'freeze-resume.mp4';engine.render(p,out)
        from PIL import ImageChops,ImageStat
        early=self.frame(out,.2);late=self.frame(out,1.2);resumed=self.frame(out,2.2)
        self.assertLess(sum(ImageStat.Stat(ImageChops.difference(early,late)).mean),3)
        self.assertGreater(sum(ImageStat.Stat(ImageChops.difference(late,resumed)).mean),15)
        p=self.project();p['annotations']=[{'points':[[.2,.2],[.8,.2],[.8,.8],[.2,.8]],'start':.5,'end':1.5,'draw_duration':.4,'stroke':.02}]
        out=self.work/'trace.mp4';engine.render(p,out)
        self.assertLess(self.frame(out,.2).getpixel((60,20))[0],20)
        self.assertGreater(self.frame(out,1).getpixel((60,20))[0],180)
        self.assertLess(self.frame(out,2).getpixel((60,20))[0],20)
        with self.assertRaises(ValueError):validate({**self.project(),'annotations':[{'points':[[2,.2],[.8,.2]]}]})

    def test_measured_caption_exit_and_entry(self):
        p=self.project();p['texts']=[{'text':'ELYTRON','size':16,'y':.5,'start':0,'end':1.5,
           'exit':{'type':'right','duration':.4,'ease':'reference-out'}}]
        out=self.work/'caption-exit.mp4';engine.render(p,out)
        def white_center(image):
            points=[x for y in range(35,65) for x in range(160) if min(image.getpixel((x,y)))>170]
            return sum(points)/len(points) if points else None
        self.assertLess(abs(white_center(self.frame(out,.5))-80),5)
        self.assertGreater(white_center(self.frame(out,1.3)),85)
        self.assertIsNone(white_center(self.frame(out,1.6)))
        # Check actual frame positions, not only the overall duration: VFR overlays
        # must share the main video's time base to avoid repeated/skipped motion frames.
        from video_tools.text import overlay
        from video_tools.animation import easing_value
        from video_tools.model import validate
        import array
        spec=validate(p)['texts'][0];png=self.work/'caption-bounds.png';overlay(spec,160,100,png)
        bbox=Image.open(png).getbbox();distance=160-bbox[0]+1
        buf=subprocess.check_output([engine.executable('ffmpeg'),'-v','error','-i',str(out),'-an','-f','rawvideo','-pix_fmt','rgb24','-threads','1','-'])
        base=white_center(Image.frombytes('RGB',(160,100),buf[:48000]))
        for frame in range(34,43):
            image=Image.frombytes('RGB',(160,100),buf[frame*48000:(frame+1)*48000])
            # Before clipping begins, the whole glyph block translates as a unit.
            expected=base+round(distance*easing_value((frame/30-1.1)/.4,'reference-out'))
            if expected<110:self.assertAlmostEqual(white_center(image),expected,delta=2.5)
        p['texts'][0].update(end=2,entrance={'type':'left','duration':.2,'ease':'reference-in'})
        engine.render(p,self.work/'caption-entry.mp4')

    def test_readonly_inspect_overlap_freeze_and_active_layers(self):
        from video_tools.inspect import inspect_timeline
        p=self.project();p['clips']=[{'path':str(self.source),'duration':1.5,'speed':2,'transition':{'type':'pushleft','duration':.3}},
                                    {'path':str(self.source),'duration':1,'freeze_at':.8,'transition':{'type':'cut'}}]
        p['texts']=[{'text':'x','start':.1,'end':.5}]
        p['overlays']=[{'path':str(self.red),'start':1.1,'end':1.6}]
        p['annotations']=[{'points':[[.2,.2],[.8,.2]],'start':1.3,'end':1.7}]
        p['audio_tracks']=[{'path':str(self.voice),'start':1,'duration':1}]
        original=copy.deepcopy(p);r=inspect_timeline(p,at=1.2)
        self.assertEqual(p,original)
        self.assertEqual(r['frames'],66);self.assertEqual(r['clips'][1]['start_frame'],36)
        self.assertEqual(r['clips'][0]['source']['end'],3)
        self.assertEqual(r['clips'][1]['source'],{'start':.8,'end':.8,'held':True})
        self.assertEqual(r['at']['clips'],[1,2]);self.assertEqual(r['at']['overlays'],[1]);self.assertEqual(r['at']['annotations'],[])
        self.assertEqual(len(r['at']['transitions']),1)
        self.assertEqual(inspect_timeline(p,at=1.299)['at']['annotations'],[])
        self.assertEqual(inspect_timeline(p,at=1.5)['at']['transitions'],[])
        self.assertTrue(inspect_timeline(p,at=2.2)['at']['outside'])
        self.assertEqual(inspect_timeline(p,at=2.2)['at']['clips'],[])
        still=inspect_timeline(self.project())['clips'][0]
        self.assertEqual(still['kind'],'image');self.assertEqual(still['source'],{'start':0,'end':0,'held':True})

    @unittest.skipUnless(importlib.util.find_spec('onnxruntime') and (Path(__file__).resolve().parents[1]/'.local/models/rvm_mobilenetv3_fp32.onnx').is_file(), 'Optional matting runtime/model not installed')
    def test_local_matting_and_running_cancellation(self):
        from video_tools.matting import matte
        model=Path(__file__).resolve().parents[1]/'.local/models/rvm_mobilenetv3_fp32.onnx'
        result=matte(self.source,self.work/'matte.mp4',model,end=.4,height=100,fps=15)
        self.assertEqual(result['frames'],6)
        event=threading.Event()
        runner=engine.Runner(callback=lambda e:event.set() if e['phase']=='Removing background' else None,cancel=event)
        owned=[];real_popen=subprocess.Popen
        def track(*args,**kwargs):
            proc=real_popen(*args,**kwargs);owned.append(proc);return proc
        with patch('subprocess.Popen',side_effect=track),self.assertRaises(engine.Cancelled):
            matte(self.source,self.work/'matte-cancelled.mp4',model,height=100,runner=runner)
        self.assertTrue(owned)
        self.assertTrue(all(p.poll() is not None for p in owned))
        self.assertFalse((self.work/'matte-cancelled.mp4').exists())


if __name__=='__main__':unittest.main()
