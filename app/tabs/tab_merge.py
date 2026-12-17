import os
import tempfile
import threading
import tkinter as tk
from tkinter import filedialog, messagebox
import customtkinter as ctk

from app.utils import get_duration


class MergeTab:
    def __init__(self, app, parent):
        self.app = app
        self.merge_files: list[str] = []

        ctk.CTkLabel(parent, text="Combine Multiple Video or Audio Files in Order",
                     font=ctk.CTkFont(size=14, weight="bold")).pack(anchor="w", padx=10, pady=(8, 4))

        self.listbox = tk.Listbox(parent, bg="#1f2937", fg="#f3f4f6", selectbackground="#2563eb",
                                  borderwidth=0, highlightthickness=0, font=("Segoe UI", 10))
        self.listbox.pack(fill="both", expand=True, padx=10, pady=4)

        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=10, pady=8)
        ctk.CTkButton(row, text="+ Add Clips", command=self.add_clips).pack(side="left")
        ctk.CTkButton(row, text="Clear", width=75, fg_color="#4b5563", command=self.clear_clips).pack(side="left", padx=6)
        self.merge_fast = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(row, text="Fast Stream Copy (same resolution/codec)", variable=self.merge_fast).pack(side="left", padx=12)
        ctk.CTkButton(row, text="Merge Clips → MP4", fg_color="#10b981", hover_color="#059669",
                      command=self.start_merge).pack(side="right")

    def add_clips(self):
        for f in filedialog.askopenfilenames(title="Select clips in order"):
            self.merge_files.append(f)
            self.listbox.insert("end", f)

    def clear_clips(self):
        self.listbox.delete(0, "end")
        self.merge_files.clear()

    def start_merge(self):
        if len(self.merge_files) < 2:
            messagebox.showinfo("Add Clips", "Add at least 2 clips to merge.")
            return
        first = self.merge_files[0]
        base = os.path.splitext(os.path.basename(first))[0]
        dst = filedialog.asksaveasfilename(
            initialdir=os.path.dirname(first),
            initialfile=f"{base}_merged.mp4",
            defaultextension=".mp4",
            filetypes=[("MP4", "*.mp4")],
        )
        if not dst or not self.app.begin_job():
            return
        threading.Thread(
            target=self._worker,
            args=(list(self.merge_files), dst, self.merge_fast.get()),
            daemon=True
        ).start()

    def _worker(self, clips: list[str], dst: str, fast: bool):
        total_dur = sum(get_duration(c) for c in clips)
        label = f"Merging {len(clips)} clips"
        self.app.q.put(("status", label))
        if fast:
            lst_path = os.path.join(tempfile.gettempdir(), f"concat_{os.getpid()}.txt")
            with open(lst_path, "w", encoding="utf-8") as f:
                for c in clips:
                    f.write(f"file '{c.replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'\n")
            cmd = ["ffmpeg", "-y", "-loglevel", "error", "-nostats", "-progress", "pipe:1",
                   "-f", "concat", "-safe", "0", "-i", lst_path, "-c", "copy", dst]
            code, tail = self.app.run_ffmpeg(cmd, total_dur, label=label)
            if os.path.exists(lst_path):
                os.remove(lst_path)
        else:
            inputs = [arg for c in clips for arg in ("-i", c)]
            fc = "".join(f"[{i}:v:0][{i}:a:0]" for i in range(len(clips))) + f"concat=n={len(clips)}:v=1:a=1[v][a]"
            cmd = ["ffmpeg", "-y", "-loglevel", "error", "-nostats", "-progress", "pipe:1",
                   *inputs, "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
                   "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", dst]
            code, tail = self.app.run_ffmpeg(cmd, total_dur, label=label)

        if code == 0 and not self.app.cancel_flag:
            self.app.q.put(("file_prog", 1.0))
            self.app.q.put(("batch_prog", (1, 1)))
            self.app.q.put(("log", f"Merged into: {dst}"))
        elif not self.app.cancel_flag:
            self.app.q.put(("log", "Merge failed:\n" + "\n".join(tail[-5:])))
        self.app.q.put(("finished", None))