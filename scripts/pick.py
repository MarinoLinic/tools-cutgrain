import json
import sys
import tkinter as tk
from tkinter import filedialog

root = tk.Tk()
root.withdraw()
root.attributes('-topmost', True)
kind = sys.argv[1]
if kind == 'folder':
    value = filedialog.askdirectory(title='Choose export folder', parent=root)
    paths = [value] if value else []
elif kind == 'project':
    value = filedialog.askopenfilename(title='Open Cutgrain project', filetypes=[('Project JSON', '*.json')], parent=root)
    paths = [value] if value else []
else:
    audio = '*.mp3 *.m4a *.wav *.flac *.opus *.ogg *.aac'
    video = '*.mp4 *.mov *.mkv *.webm *.avi *.m4v'
    images = '*.jpg *.jpeg *.png *.webp *.bmp'
    title, files = {
        'audio': ('Add music', [('Audio', audio)]),
        'sound': ('Add audio layer', [('Audio and video files', f'{audio} {video}')]),
        'media': ('Add photos and videos', [('Photos and videos', f'{images} {video}')]),
    }[kind]
    paths = list(filedialog.askopenfilenames(title=title, parent=root,
                                           filetypes=[*files, ('All files', '*.*')]))
root.destroy()
print(json.dumps(paths, ensure_ascii=False))
