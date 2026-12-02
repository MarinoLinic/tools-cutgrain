import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image, ImageDraw

from video_tools.caption_styles import face_path
from video_tools.depth_planes import behind_matte
from video_tools.editing import captions
from video_tools.motion_checks import gravity_drop
from video_tools.text import fonts, measure, overlay, wrap


class MotionAndCaptionStyles(unittest.TestCase):
    def test_large_storybook_keeps_the_older_caption_recipe_available(self):
        document = "1\n00:00:00,000 --> 00:00:03,000\nWatch the water catch the light."
        original, = captions(document, style="storybook", canvas_width=540)
        reading, = captions(document, style="storybook-reading", canvas_width=540)
        self.assertEqual((original["font_face"], original["size"]), ("story-serif", 37))
        self.assertEqual((reading["font_face"], reading["size"]), ("reading-serif", 44))
        for field in ("text", "start", "end"):
            self.assertEqual(original[field], reading[field])

    def test_motion_cli_reports_jump_and_sustained_contact(self):
        rows = [{"frame": frame, "point": (0,y), "opacity": opacity}
                for frame,y,opacity in ((1,0,.8),(2,1,.6),(3,22,.6),(4,24,0))]
        fixed = [{"frame": frame,"point": (0,24)} for frame in range(1,5)]
        config = {"tracks":{"load":rows,"bank":fixed},"checks":[
            {"kind":"step","track":"load","first":1,"last":4,"limit":8},
            {"kind":"contact","track":"load","reference":"bank","first":3,"last":4,
             "limit":1,"every_frame":True},
            {"kind":"fade","track":"load","first":1,"last":4,"limit":.001,"end_opacity":.001},
        ]}
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder)/"tracks.json"
            report = Path(folder)/"report.json"
            original = json.dumps(config)
            source.write_text(original,encoding="utf-8")
            args = [sys.executable,"vt.py","motion-check",str(source),"-o",str(report),"--print-json"]
            result = subprocess.run(args,capture_output=True,text=True)
            self.assertEqual(result.returncode,1,result.stderr)
            data = json.loads(report.read_text(encoding="utf-8"))
            self.assertEqual(data["checks"][0]["violations"],[{"frame":3,"value":21.}])
            self.assertEqual(data["checks"][1]["violations"],[{"frame":3,"value":2.}])
            self.assertEqual(data["checks"][2]["violations"],[])
            self.assertEqual(source.read_text(encoding="utf-8"),original)

    def test_gravity_holds_its_landing_and_preserves_horizontal_momentum(self):
        rising = gravity_drop((0,0),(2,0),2,25,2)
        land = gravity_drop((0,0),(2,0),2,25,6)
        afterwards = gravity_drop((0,0),(2,0),2,25,10)
        self.assertEqual(rising,((4,4),0))
        self.assertEqual(land,((10,25),1))
        self.assertEqual(afterwards,((10,25),5))

    def test_caption_style_balances_lines_and_retains_exact_text_and_clock(self):
        text = "1\n00:00:01,000 --> 00:00:03,000\nWhy would a fish farmer scoop mud onto dry land?"
        cue, = captions(text,style="storybook",canvas_width=540)
        font, emoji = fonts(round(cue["size"]),face_path(cue["font_face"]))
        lines = wrap(cue["text"],round(540*cue["width"]),font,emoji,True)
        self.assertEqual(" ".join(lines),cue["text"])
        self.assertTrue(all(measure(line,font,emoji) <= 540*cue["width"] for line in lines))
        self.assertTrue(all(len(line.split()) >= 2 for line in lines))
        self.assertEqual((cue["start"],cue["end"],cue["size"]),(1.,3.,37))
        with tempfile.TemporaryDirectory() as folder:
            picture = Path(folder)/"text.png"
            overlay(cue,540,960,picture)
            with Image.open(picture) as rendered:
                self.assertLess(rendered.getbbox()[3],910)
                self.assertGreater(rendered.getbbox()[1],725)

    def test_foreground_matte_does_not_tint_its_background(self):
        base = Image.new("RGB",(95,62),(0,120,46))
        matte = Image.new("L",base.size)
        ImageDraw.Draw(matte).rectangle((20,18,68,46),fill=255)
        base.paste((233,14,15),(0,0,95,62),matte)
        result = behind_matte(base,matte,6.)
        self.assertEqual(result.getpixel((40,30)),(233,14,15))
        self.assertLess(result.getpixel((16,30))[0],4)
