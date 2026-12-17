import os
import shutil
import tempfile
import threading
from tkinter import messagebox
import customtkinter as ctk

from app.media_engine import build_video_codec_args
from app.utils import get_duration, unique_path


class SubToolsTab:
    def __init__(self, app, parent):
        self.app = app

        f1 = ctk.CTkFrame(parent)
        f1.pack(fill="x", padx=6, pady=6)
        ctk.CTkLabel(f1, text="Import Subtitles into Video (Burn-In or Toggleable Track)",
                     font=ctk.CTkFont(size=14, weight="bold")).pack(anchor="w", padx=10, pady=(8, 4))

        r_vid = ctk.CTkFrame(f1, fg_color="transparent")
        r_vid.pack(fill="x", padx=10, pady=3)
        ctk.CTkLabel(r_vid, text="Video File:", width=95, anchor="w").pack(side="left")
        self.sub_vid_var = ctk.StringVar()
        ctk.CTkEntry(r_vid, textvariable=self.sub_vid_var).pack(side="left", fill="x", expand=True)
        ctk.CTkButton(r_vid, text="Browse", width=85, command=lambda: self.app.pick_file(self.sub_vid_var)).pack(side="left", padx=(6, 0))

        r_sub = ctk.CTkFrame(f1, fg_color="transparent")
        r_sub.pack(fill="x", padx=10, pady=3)
        ctk.CTkLabel(r_sub, text="Subtitle File:", width=95, anchor="w").pack(side="left")
        self.sub_file_var = ctk.StringVar()
        ctk.CTkEntry(r_sub, textvariable=self.sub_file_var, placeholder_text=".srt, .ass, or .vtt").pack(side="left", fill="x", expand=True)
        ctk.CTkButton(r_sub, text="Browse", width=85, command=lambda: self.app.pick_file(self.sub_file_var)).pack(side="left", padx=(6, 0))

        r_opt = ctk.CTkFrame(f1, fg_color="transparent")
        r_opt.pack(fill="x", padx=10, pady=6)
        self.sub_mode = ctk.StringVar(value="Burn-in (Hardsub)")
        ctk.CTkComboBox(r_opt, variable=self.sub_mode,
                        values=["Burn-in (Hardsub)", "Soft-Mux into MP4", "Soft-Mux into MKV"],
                        state="readonly", width=180).pack(side="left")

        ctk.CTkLabel(r_opt, text="Font Size:").pack(side="left", padx=(14, 4))
        self.sub_fsize = ctk.StringVar(value="24")
        ctk.CTkEntry(r_opt, textvariable=self.sub_fsize, width=50).pack(side="left")

        self.sub_bg_box = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(r_opt, text="Dark Caption Box", variable=self.sub_bg_box).pack(side="left", padx=14)
        ctk.CTkButton(r_opt, text="Apply Subtitles", command=self.start_apply_subs).pack(side="right")

        f2 = ctk.CTkFrame(parent)
        f2.pack(fill="x", padx=6, pady=6)
        ctk.CTkLabel(f2, text="Extract Embedded Subtitles or Convert (.srt / .vtt / .ass)",
                     font=ctk.CTkFont(size=14, weight="bold")).pack(anchor="w", padx=10, pady=(8, 4))

        r_ext = ctk.CTkFrame(f2, fg_color="transparent")
        r_ext.pack(fill="x", padx=10, pady=6)
        self.ext_src_var = ctk.StringVar()
        ctk.CTkEntry(r_ext, textvariable=self.ext_src_var, placeholder_text="Pick .mkv/.mp4 (extract) or .vtt/.ass (convert)").pack(side="left", fill="x", expand=True)
        ctk.CTkButton(r_ext, text="Browse", width=85, command=lambda: self.app.pick_file(self.ext_src_var)).pack(side="left", padx=6)
        self.ext_fmt_var = ctk.StringVar(value="srt")
        ctk.CTkComboBox(r_ext, variable=self.ext_fmt_var, values=["srt", "vtt", "ass"], state="readonly", width=75).pack(side="left", padx=(0, 6))
        ctk.CTkButton(r_ext, text="Extract / Convert", command=self.start_extract_subs).pack(side="left")

    def load_from_ai(self, vid_path: str, srt_path: str):
        if vid_path:
            self.sub_vid_var.set(vid_path)
        self.sub_file_var.set(srt_path)

    def start_apply_subs(self):
        vid, sub = self.sub_vid_var.get().strip(), self.sub_file_var.get().strip()
        if not os.path.exists(vid) or not os.path.exists(sub):
            messagebox.showinfo("Missing Files", "Select both a valid video and subtitle file.")
            return
        if not self.app.begin_job():
            return
        threading.Thread(
            target=self._apply_worker,
            args=(vid, sub, self.sub_mode.get(), self.sub_fsize.get(), self.sub_bg_box.get()),
            daemon=True
        ).start()

    def _apply_worker(self, vid: str, sub: str, mode: str, fsize: str, bg_box: bool):
        folder = os.path.dirname(vid)
        name = os.path.splitext(os.path.basename(vid))[0]
        dur = get_duration(vid)
        label = f"Applying subtitles ({mode})"
        self.app.q.put(("status", label))

        if mode == "Burn-in (Hardsub)":
            dst = unique_path(os.path.join(folder, f"{name}_subbed.mp4"))
            ext = os.path.splitext(sub)[1] or ".srt"
            tmp_name = f"tmp_sub_{os.getpid()}{ext}"
            tmp_path = os.path.join(tempfile.gettempdir(), tmp_name)
            shutil.copy2(sub, tmp_path)
            style = f"FontSize={fsize or 24},PrimaryColour=&H00FFFFFF" + (
                ",BorderStyle=4,BackColour=&H80000000,Outline=0" if bg_box else ",Outline=2,Shadow=1")
            hw = self.app.gpu_encoders[0] if (self.app.convert_tab.use_gpu_var.get() and self.app.gpu_encoders) else None
            v_args = build_video_codec_args("H.264 (Compatible)", "mp4", 80, hw)
            cmd = ["ffmpeg", "-y", "-loglevel", "error", "-nostats", "-progress", "pipe:1",
                   "-i", vid, "-vf", f"subtitles={tmp_name}:force_style='{style}'",
                   *v_args, "-c:a", "copy", "-movflags", "+faststart", dst]
            code, tail = self.app.run_ffmpeg(cmd, dur, label=label, cwd=tempfile.gettempdir())
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        else:
            is_mp4 = "MP4" in mode
            dst = unique_path(os.path.join(folder, f"{name}_muxed.{'mp4' if is_mp4 else 'mkv'}"))
            cmd = ["ffmpeg", "-y", "-loglevel", "error", "-nostats", "-progress", "pipe:1",
                   "-i", vid, "-i", sub, "-c:v", "copy", "-c:a", "copy", "-c:s", "mov_text" if is_mp4 else "srt", dst]
            code, tail = self.app.run_ffmpeg(cmd, dur, label=label)

        if code == 0 and not self.app.cancel_flag:
            self.app.q.put(("file_prog", 1.0))
            self.app.q.put(("batch_prog", (1, 1)))
            self.app.q.put(("log", f"Saved: {dst}"))
        elif not self.app.cancel_flag:
            self.app.q.put(("log", "Subtitle job failed:\n" + "\n".join(tail[-5:])))
        self.app.q.put(("finished", None))

    def start_extract_subs(self):
        src = self.ext_src_var.get().strip()
        if not os.path.exists(src):
            messagebox.showinfo("Select File", "Pick a valid video or subtitle file.")
            return
        if not self.app.begin_job():
            return
        fmt = self.ext_fmt_var.get()
        dst = unique_path(os.path.splitext(src)[0] + f"_extracted.{fmt}")

        def worker():
            self.app.q.put(("status", f"Extracting/converting subtitles to .{fmt}..."))
            is_sub = os.path.splitext(src)[1].lower() in (".srt", ".vtt", ".ass")
            cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", src, *([] if is_sub else ["-map", "0:s:0?"]), dst]
            code, tail = self.app.run_ffmpeg(cmd, 1.0, label="Extracting")
            if code == 0:
                self.app.q.put(("file_prog", 1.0))
                self.app.q.put(("batch_prog", (1, 1)))
                self.app.q.put(("log", f"Extracted: {dst}"))
            else:
                self.app.q.put(("log", "Extract failed:\n" + "\n".join(tail[-5:])))
            self.app.q.put(("finished", None))

        threading.Thread(target=worker, daemon=True).start()