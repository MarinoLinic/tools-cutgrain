import os
import tempfile
import copy
import json
import shutil
import subprocess
import unittest
import uuid
from pathlib import Path
from PIL import Image
from video_tools import engine
from video_tools.effects import PRESETS, filters as effect_filters
from video_tools.model import validate
from video_tools.bundle import save_bundle, default_output
from video_tools.cli import main


class EffectsProjectsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = Path(os.environ.get("VT_TEST_DIR", tempfile.gettempdir())) / "video-tools-effects" / uuid.uuid4().hex
        cls.work.mkdir(parents=True)
        cls.red = cls.work / 'red.png'
        cls.blue = cls.work / 'blue.png'
        Image.new('RGB', (96, 96), '#ee2020').save(cls.red)
        Image.new('RGBA', (96, 96), '#2020ee').save(cls.blue)

    def project(self):
        return {'canvas': {'width': 96, 'height': 96, 'fps': 30}, 'clips': [{'path': str(self.red), 'duration': 1.2, 'transition': {'type': 'cut'}}]}

    def pixel(self, source, at):
        r = subprocess.run([engine.executable('ffmpeg'), '-v', 'error', '-ss', str(at), '-i', str(source), '-frames:v', '1', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], capture_output=True, check=True, creationflags=engine.HIDDEN)
        return tuple(r.stdout[(48*96+48)*3:(48*96+48)*3+3])

    def test_presets_real_encoder(self):
        for preset in PRESETS:
            with self.subTest(preset=preset):
                self.assertIsInstance(effect_filters({'preset': preset}), list)
        p = self.project(); p['effects'] = {'preset': 'mono'}
        result = engine.render(p, self.work / 'mono.mp4')
        self.assertAlmostEqual(result['duration'], 1.2, places=1)
        r,g,b = self.pixel(self.work/'mono.mp4', .2)
        self.assertLess(max(r,g,b)-min(r,g,b), 5)

    def test_timed_opacity_overlay_and_clip_effects(self):
        p=self.project();p['clips'][0]['effects']={'saturation':0}
        p['overlays']=[{'path':str(self.blue),'start':.4,'end':.8,'opacity':.5,'width':1}]
        out=self.work/'overlay.mp4';engine.render(p,out)
        for at in (.1,1):
            rgb=self.pixel(out,at);self.assertLess(max(rgb)-min(rgb),5)
        rgb=self.pixel(out,.6);self.assertGreater(rgb[2]-rgb[0],60)

    def test_portable_folder_default_export_and_safe_replacement(self):
        p=self.project();p['overlays']=[{'path':str(self.blue)}]
        p['export']={'filename':'saved.mp4','quality':26,'codec':'h264'}
        folder=self.work/'original';save_bundle(p,folder)
        raw=json.loads((folder/'project.json').read_text())
        self.assertFalse(Path(raw['clips'][0]['path']).is_absolute())
        self.assertEqual(len(list((folder/'assets').iterdir())),2)
        with self.assertRaises(ValueError): save_bundle(p,folder)
        save_bundle(raw,folder,base=folder,overwrite=True)
        resaved=json.loads((folder/'project.json').read_text())
        self.assertEqual(resaved['clips'][0]['name'],'red.png')
        self.assertEqual(resaved['overlays'][0]['name'],'blue.png')
        self.assertEqual(len(list(folder.glob('project.backup-*.json'))),1)
        self.assertEqual(len(list((folder/'assets').iterdir())),2)
        moved=self.work/'moved';shutil.copytree(folder,moved)
        self.assertEqual(main(['render',str(moved/'project.json'),'--print-json']),0)
        self.assertTrue(default_output(raw,moved).exists())
        self.assertTrue(self.red.exists())

    def test_invalid_settings_rejected(self):
        for update in ({'effects':{'preset':'bogus'}},{'effects':{'hue':float('nan')}},{'effects':{'raw_filter':'movie=secret'}},{'export':{'filename':'../escape.mp4'}},{'overlays':[{'path':str(self.blue),'end':4}]}):
            with self.subTest(update=update), self.assertRaises(ValueError):
                validate({**self.project(),**update})

    def test_conversion_effects(self):
        source=self.work/'convert-source.mp4';engine.render(self.project(),source)
        out=self.work/'convert-mono.mp4';engine.convert(source,out,effects={'preset':'mono'})
        rgb=self.pixel(out,.2);self.assertLess(max(rgb)-min(rgb),5)

    def test_looping_video_overlay(self):
        p=self.project();p['clips'][0]['path']=str(self.blue);p['clips'][0]['duration']=.2
        source=self.work/'blue-overlay.mp4';engine.render(p,source)
        p=self.project();p['overlays']=[{'path':str(source),'start':.3,'end':1.1,'opacity':1}]
        out=self.work/'looping-overlay.mp4';engine.render(p,out)
        r,g,b=self.pixel(out,.9);self.assertGreater(b-r,100)
        r,g,b=self.pixel(out,.1);self.assertGreater(r-b,100)
        p['overlays'][0]['source_start']=2
        with self.assertRaisesRegex(ValueError,'beyond'):
            engine.render(p,self.work/'invalid-video-overlay.mp4')
