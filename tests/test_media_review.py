import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image

from video_tools import engine


class MediaReviewTests(unittest.TestCase):
    def video(self, path, colors, tone):
        subprocess.run([
            engine.executable("ffmpeg"), "-nostdin", "-v", "error",
            "-f", "lavfi", "-i", f"color={colors[0]}:s=160x96:r=10:d=0.6",
            "-f", "lavfi", "-i", f"color={colors[1]}:s=160x96:r=10:d=0.6",
            "-f", "lavfi", "-i", f"sine={tone}:sample_rate=48000:duration=1.2",
            "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
            "-map","[v]","-map","2:a","-c:v","libx264","-pix_fmt","yuv420p","-c:a","aac",
            str(path)
        ], check=True,creationflags=engine.HIDDEN)

    def test_encoded_cut_guides_sounded_comparison_and_existing_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            old, new = base/"older cut.mp4", base/"current cut.mp4"
            self.video(old, ("red","yellow"), 400)
            self.video(new, ("blue","green"), 700)
            originals = [hashlib.sha256(path.read_bytes()).digest() for path in (old,new)]
            out = base/"inspection"
            arguments = [sys.executable,"vt.py","review-media",str(new),"-o",str(out),
                         "--against",str(old),"--cut-frame","7","--guide-y",".5",
                         "--region",".32",".48",".10",".10",
                         "--range",".2",".9","--width","160","--print-json"]
            command = subprocess.run(arguments,capture_output=True,text=True,creationflags=engine.HIDDEN)
            self.assertEqual(command.returncode,0,command.stderr)
            receipt = json.loads(command.stdout)["results"][0]["review"]
            self.assertEqual(receipt["frames"],[5,6,7,8])
            self.assertEqual(receipt["cut_frames"],[7])
            self.assertEqual(receipt["guide_y"],[.5])
            self.assertEqual(receipt["region"],[.32,.48,.10,.10])
            self.assertGreater(receipt["measurements"][0]["earlier"]["luma_mean"],
                               receipt["measurements"][0]["current"]["luma_mean"]+30)
            with Image.open(out/"frames-01.jpg") as sheet:
                r,g,b = sheet.getpixel((50,49))
                self.assertGreater(r,max(g,b)+110)
                r,g,b = sheet.getpixel((210,49))
                self.assertGreater(b,max(r,g)+110)
                r,g,b = sheet.getpixel((50,191))
                self.assertGreater(min(r,g),b+100)
                r,g,b = sheet.getpixel((210,191))
                self.assertGreater(g,max(r,b)+65)
                r,g,b = sheet.getpixel((210,78))
                self.assertGreater(r,100)
                self.assertGreater(g,90)
            clip = out/"motion-01.mp4"
            streams = engine.probe(clip)["streams"]
            self.assertEqual([(s["width"],s["height"]) for s in streams if s["codec_type"]=="video"],[(320,96)])
            pcm = subprocess.check_output([engine.executable("ffmpeg"),"-v","error","-i",str(clip),
                                           "-vn","-f","s16le","-ac","1","-ar","8000","-"],
                                          creationflags=engine.HIDDEN)
            samples = [int.from_bytes(pcm[i:i+2],"little",signed=True) for i in range(0,len(pcm),2)]
            crossings = sum(a<0<=b for a,b in zip(samples,samples[1:]))
            self.assertAlmostEqual(crossings*8000/len(samples),700,delta=30)
            prior_files = sorted(out.iterdir())
            repeated = subprocess.run(arguments,capture_output=True,text=True,creationflags=engine.HIDDEN)
            self.assertNotEqual(repeated.returncode,0)
            self.assertEqual(sorted(out.iterdir()),prior_files)
            self.assertEqual([hashlib.sha256(path.read_bytes()).digest() for path in (old,new)],originals)
            overview = subprocess.run(
                [sys.executable,"vt.py","review-media",str(new),"-o",str(base/"overview"),
                 "--interval",".2","--at",".65","--width","160","--print-json"],
                capture_output=True,text=True,creationflags=engine.HIDDEN,
            )
            self.assertEqual(overview.returncode,0,overview.stderr)
            times = json.loads(overview.stdout)["results"][0]["review"]["times"]
            self.assertEqual([round(t,3) for t in times],[0,.2,.4,.6,.65,.8,1.0])
            with Image.open(base/"overview"/"frames-01.jpg") as full, Image.open(base/"overview"/"frames-02.jpg") as tail:
                self.assertEqual(full.size, (544, 301))
                self.assertEqual(tail.size, (188, 155))
