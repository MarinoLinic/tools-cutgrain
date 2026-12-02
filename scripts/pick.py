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
    value = filedialog.askopenfilename(title='Open Video Tools project', filetypes=[('Project JSON', '*.json')], parent=root)
    paths = [value] if value else []
else:
    paths = list(filedialog.askopenfilenames(title='Add music' if kind == 'audio' else 'Add photos and videos', parent=root,
        filetypes=[('Audio', '*.mp3 *.m4a *.wav *.flac *.opus *.ogg')] if kind == 'audio' else
        [('Photos and videos', '*.jpg *.jpeg *.png *.webp *.bmp *.mp4 *.mov *.mkv *.webm *.avi *.m4v'), ('All files', '*.*')]))
root.destroy()
print(json.dumps(paths, ensure_ascii=False))
