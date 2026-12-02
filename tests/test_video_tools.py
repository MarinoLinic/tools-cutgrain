import os
import tempfile
"""Real encoders and failure boundaries; generated fixtures remain in user trash."""
import copy
import json
import subprocess
import sys
import threading
import time
import unittest
import uuid
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from video_tools import engine
from video_tools.model import validate, duration, TRANSITIONS
from video_tools.text import overlay
from video_tools.cli import main


class VideoToolsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = Path(os.environ.get("VT_TEST_DIR", tempfile.gettempdir())) / "video-tools-tests" / uuid.uuid4().hex[:12]
        cls.work.mkdir(parents=True)
        cls.red = cls.work / 'red.png'
        cls.blue = cls.work / 'blue.png'
        Image.new('RGB', (160, 100), '#dd453c').save(cls.red)
        Image.new('RGB', (160, 100), '#4685c8').save(cls.blue)
        cls.source = cls.work / 'source.mp4'
        subprocess.run([engine.executable('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin',
                        '-f', 'lavfi', '-i', 'testsrc2=size=160x100:rate=30:duration=3',
                        '-f', 'lavfi', '-i', 'sine=frequency=440:duration=3', '-c:v', 'libx264',
                        '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(cls.source)], check=True,
                       capture_output=True, creationflags=engine.HIDDEN)

    def project(self, transition='fade'):
        return {'version':1,'canvas':{'width':160,'height':100,'fps':30},
                'clips':[{'path':str(self.red),'duration':.6,'transition':{'type':transition,'duration':.2}},
                         {'path':str(self.blue),'duration':.6,'transition':{'type':'cut'}}]}

    def test_duration_and_relative_paths(self):
        raw = self.project()
        raw['clips'][0]['path'] = 'red.png'
        p = validate(raw, self.work)
        self.assertEqual(duration(p), 1)
        self.assertEqual(p['clips'][0]['path'], str(self.red.resolve()))
        self.assertEqual(raw['clips'][0]['path'], 'red.png')

    def test_validation_boundaries(self):
        for patch in [lambda p:p['canvas'].update(width=161), lambda p:p['canvas'].update(fps=float('nan')),
                      lambda p:p['clips'][0].update(duration=-1), lambda p:p['clips'][0].update(speed=0),
                      lambda p:p['clips'][0]['transition'].update(type='unknown'),
                      lambda p:p['clips'][0]['transition'].update(duration=1),
                      lambda p:p.update(clips=[]), lambda p:p.update(version=2),
                      lambda p:p.update(texts=[{'text':'x','start':2}])]:
            with self.subTest(patch=patch):
                raw=self.project();patch(raw)
                with self.assertRaises(ValueError): validate(raw)

    def test_every_transition_renders(self):
        for transition in TRANSITIONS:
            with self.subTest(transition=transition):
                out = self.work / f'transition-{transition}.mp4'
                r = engine.render(self.project(transition), out)
                expected = 1.2 if transition == 'cut' else 1
                self.assertAlmostEqual(r['duration'],expected,delta=.05)
                self.assertGreater(out.stat().st_size,1000)

    def test_conversion_formats(self):
        for ext in ('mp4','mov','mkv','webm','avi','gif'):
            with self.subTest(format=ext):
                out=self.work / f'converted.{ext}'
                r=engine.convert(self.source,out,start=.5,end=1.5,height=80)
                self.assertAlmostEqual(r['duration'],1,delta=.15)
                stream=next(s for s in r['media']['streams'] if s['codec_type']=='video')
                self.assertEqual(stream['height'],80)
                self.assertEqual(any(s['codec_type']=='audio' for s in r['media']['streams']),ext!='gif')

    def test_project_gif_consumes_audio_graph(self):
        out=self.work/'project.gif'
        r=engine.render(self.project(),out)
        self.assertAlmostEqual(r['duration'],1,delta=.15)

    def test_mixed_cut_and_fade_chain(self):
        p=self.project('cut')
        p['clips'][1]['transition']={'type':'circleopen','duration':.2}
        p['clips'].append({'path':str(self.red),'duration':.6,'transition':{'type':'cut'}})
        r=engine.render(p,self.work/'cut-then-fade.mp4')
        self.assertAlmostEqual(r['duration'],1.6,delta=.05)

    def test_h265_conversion(self):
        r=engine.convert(self.source,self.work/'h265.mp4',start=0,end=1,codec='h265')
        stream=next(s for s in r['media']['streams'] if s['codec_type']=='video')
        self.assertEqual(stream['codec_name'],'hevc')
        self.assertEqual(stream['codec_tag_string'],'hvc1')

    def test_speed_and_mute(self):
        r=engine.convert(self.source,self.work/'fast.mp4',start=.5,end=2.5,speed=2,mute=True)
        self.assertAlmostEqual(r['duration'],1,delta=.05)
        self.assertFalse(any(s['codec_type']=='audio' for s in r['media']['streams']))
        r=engine.convert(self.source,self.work/'slow.mp4',start=.5,end=1.5,speed=.5)
        self.assertAlmostEqual(r['duration'],2,delta=.05)

    def test_join_original_audio_and_music(self):
        p=self.project('wipeleft')
        for c in p['clips']:
            c.update(path=str(self.source),start=.5,speed=2,volume=.4)
        p['music']={'path':str(self.source),'volume':.3,'start':1,'loop':True,'fade_in':.1,'fade_out':.1}
        p['texts']=[{'text':'Hello 💔 čćž','size':14,'box':True}]
        r=engine.render(p,self.work/'mixed.mp4')
        self.assertAlmostEqual(r['duration'],1,delta=.05)
        self.assertTrue(any(s['codec_type']=='audio' for s in r['media']['streams']))

    def test_audio_formats(self):
        for ext in ('mp3','wav','m4a','flac','opus'):
            with self.subTest(format=ext):
                r=engine.audio(self.source,self.work/f'audio.{ext}',start=.5,end=1.5)
                self.assertAlmostEqual(r['duration'],1,delta=.10)
                self.assertFalse(any(s['codec_type']=='video' for s in r['media']['streams']))

    def test_thumbnail(self):
        r=engine.thumbnail(self.source,self.work/'frame.png',timepoint=1,width=128)
        with Image.open(r['files'][0]) as im:
            self.assertEqual(im.size,(128,80))

    def test_output_and_source_protection(self):
        target=self.work/'existing.mp4';target.write_bytes(b'KEEP THIS FILE')
        with self.assertRaises(ValueError): engine.convert(self.source,target)
        self.assertEqual(target.read_bytes(),b'KEEP THIS FILE')
        with self.assertRaises(ValueError): engine.convert(self.source,self.source,overwrite=True)
        r=engine.convert(self.source,target,start=0,end=1,overwrite=True)
        backups=list(self.work.glob('existing.mp4.backup-*'))
        self.assertEqual(len(backups),1)
        self.assertEqual(backups[0].read_bytes(),b'KEEP THIS FILE')
        self.assertGreater(r['bytes'],1000)

    def test_invalid_input_ranges(self):
        with self.assertRaises(ValueError):engine.convert(self.source,self.work/'bad-range.mp4',start=2,end=1)
        p=self.project();p['clips'][0].update(path=str(self.source),start=2.9,duration=1)
        with self.assertRaises(ValueError):engine.render(p,self.work/'too-long.mp4')
        self.assertFalse((self.work/'too-long.mp4').exists())

    def test_unicode_text_and_autofit(self):
        target=self.work/'text.png'
        overlay({'text':'Halloween\n💔 čćž','size':28,'width':.9,'y':.5},320,240,target)
        with Image.open(target) as im:
            self.assertEqual(im.mode,'RGBA')
            self.assertIsNotNone(im.getbbox())
            pixels = im.get_flattened_data() if hasattr(im, 'get_flattened_data') else im.getdata()
            self.assertGreater(sum(1 for r,g,b,a in pixels if a and r>g*1.3 and r>b*1.1),10)

    def test_running_cancellation(self):
        event=threading.Event();runner=engine.Runner(cancel=event)
        timer=threading.Timer(.3,event.set);timer.start()
        start=time.monotonic()
        with self.assertRaises(engine.Cancelled):
            runner.run(['-re','-f','lavfi','-i','testsrc2=size=160x100:rate=30',
                        '-t','20','-c:v','libx264',str(runner.work/'cancel.mp4')],'Test cancellation',20)
        timer.join()
        self.assertLess(time.monotonic()-start,5)

    def test_cli_json_and_caller_output(self):
        command=[sys.executable,'-X','utf8',str(ROOT/'vt.py')]
        r=subprocess.run(command+['convert',str(self.source),'--start','0','--end','1','--print-json'],cwd=self.work,
                         capture_output=True,text=True,encoding='utf-8',creationflags=engine.HIDDEN)
        self.assertEqual(r.returncode,0,r.stderr)
        report=json.loads(r.stdout)
        self.assertEqual(Path(report['results'][0]['files'][0]),self.work/'source-converted.mp4')
        r=subprocess.run(command+['convert',str(self.source),'--start','8','--print-json'],cwd=self.work,
                         capture_output=True,text=True,encoding='utf-8',creationflags=engine.HIDDEN)
        self.assertEqual(r.returncode,1)
        self.assertEqual(json.loads(r.stdout)['results'][0]['status'],'failed')

    def test_cli_batch_and_dry_run(self):
        command=[sys.executable,'-X','utf8',str(ROOT/'vt.py')]
        r=subprocess.run(command+['convert',str(self.source),str(self.work/'missing.mp4'),'-o',str(self.work/'batch'),
                                 '--start','0','--end','1','--print-json'],capture_output=True,text=True,encoding='utf-8',creationflags=engine.HIDDEN)
        report=json.loads(r.stdout)
        self.assertEqual(r.returncode,1)
        self.assertEqual([x['status'] for x in report['results']],['saved','failed'])
        r=subprocess.run(command+['convert',str(self.source),'-o',str(self.work/'planned.mp4'),'--dry-run','--print-json'],
                         capture_output=True,text=True,encoding='utf-8',creationflags=engine.HIDDEN)
        self.assertEqual(r.returncode,0)
        self.assertEqual(json.loads(r.stdout)['results'][0]['status'],'planned')
        self.assertFalse((self.work/'planned.mp4').exists())


if __name__=='__main__':unittest.main(verbosity=2)
