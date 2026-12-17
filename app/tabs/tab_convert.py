import os
import threading
import tkinter as tk
from tkinter import filedialog, messagebox
import customtkinter as ctk

from app.config import ALL_FORMATS, AUDIO_FORMATS, IMAGE_FORMATS
from app.media_engine import build_video_codec_args, quality_to_crf
from app.utils import get_duration, parse_time_to_sec, unique_path


class ConvertTab:
    def __init__(self, app, parent):
        self.app = app
        self.files: list[str] = []

        parent.grid_columnconfigure(0, weight=1)
        parent.grid_columnconfigure(1, weight=1)
        parent.grid_rowconfigure(0, weight=1)

        left = ctk.CTkFrame(parent)
        left.grid(row=0, column=0, sticky="nsew", padx=(4, 6), pady=4)
        ctk.CTkLabel(left, text="Input Media Queue", font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=10, pady=(8, 4))

        self.listbox = tk.Listbox(left, selectmode="extended", bg="#1f2937", fg="#f3f4f6",
                                  selectbackground="#2563eb", borderwidth=0, highlightthickness=0, font=("Segoe UI", 10))
        self.listbox.pack(fill="both", expand=True, padx=10, pady=4)

        b_row = ctk.CTkFrame(left, fg_color="transparent")
        b_row.pack(fill="x", padx=10, pady=8)
        ctk.CTkButton(b_row, text="+ Add Files", width=95, command=self.add_files).pack(side="left")
        ctk.CTkButton(b_row, text="Remove", width=80, fg_color="#4b5563", command=self.remove_selected).pack(side="left", padx=6)
        ctk.CTkButton(b_row, text="Clear", width=70, fg_color="#4b5563", command=self.clear_files).pack(side="left")

        right = ctk.CTkScrollableFrame(parent)
        right.grid(row=0, column=1, sticky="nsew", padx=(6, 4), pady=4)

        ctk.CTkLabel(right, text="Format & Hardware", font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=8, pady=(6, 4))

        r1 = ctk.CTkFrame(right, fg_color="transparent")
        r1.pack(fill="x", padx=8, pady=3)
        ctk.CTkLabel(r1, text="Output Format:", width=110, anchor="w").pack(side="left")
        self.fmt_var = ctk.StringVar(value="mp4")
        ctk.CTkComboBox(r1, variable=self.fmt_var, values=ALL_FORMATS, state="readonly", width=120).pack(side="left")

        r2 = ctk.CTkFrame(right, fg_color="transparent")
        r2.pack(fill="x", padx=8, pady=3)
        ctk.CTkLabel(r2, text="Video Codec:", width=110, anchor="w").pack(side="left")
        self.codec_var = ctk.StringVar(value="H.264 (Compatible)")
        ctk.CTkComboBox(r2, variable=self.codec_var, values=["H.264 (Compatible)", "H.265 / HEVC"],
                        state="readonly", width=170).pack(side="left")

        self.use_gpu_var = ctk.BooleanVar(value=True)
        self.gpu_chk = ctk.CTkCheckBox(right, text="Use GPU Hardware Acceleration", variable=self.use_gpu_var)
        self.gpu_chk.pack(anchor="w", padx=8, pady=6)

        q_hdr = ctk.CTkFrame(right, fg_color="transparent")
        q_hdr.pack(fill="x", padx=8, pady=(8, 0))
        ctk.CTkLabel(q_hdr, text="Quality Control:", font=ctk.CTkFont(weight="bold")).pack(side="left")
        self.qual_lbl = ctk.CTkLabel(q_hdr, text="75% (High · CRF 20)", text_color="#60a5fa")
        self.qual_lbl.pack(side="right")

        self.qual_var = ctk.IntVar(value=75)
        ctk.CTkSlider(right, from_=10, to=100, number_of_steps=90, variable=self.qual_var,
                      command=self._on_quality_slide).pack(fill="x", padx=8, pady=4)

        self.target_mb_enabled = ctk.BooleanVar(value=False)
        t_row = ctk.CTkFrame(right, fg_color="transparent")
        t_row.pack(fill="x", padx=8, pady=4)
        ctk.CTkCheckBox(t_row, text="Compress to Target Size (MB):", variable=self.target_mb_enabled).pack(side="left")
        self.target_mb_var = ctk.StringVar(value="25")
        ctk.CTkEntry(t_row, textvariable=self.target_mb_var, width=65).pack(side="left", padx=6)

        r3 = ctk.CTkFrame(right, fg_color="transparent")
        r3.pack(fill="x", padx=8, pady=4)
        ctk.CTkLabel(r3, text="Resolution:", width=110, anchor="w").pack(side="left")
        self.res_var = ctk.StringVar(value="Original")
        ctk.CTkComboBox(r3, variable=self.res_var, values=["Original", "1080p", "720p", "480p", "360p"],
                        state="readonly", width=130).pack(side="left")

        r4 = ctk.CTkFrame(right, fg_color="transparent")
        r4.pack(fill="x", padx=8, pady=4)
        ctk.CTkLabel(r4, text="Audio:", width=110, anchor="w").pack(side="left")
        self.audio_var = ctk.StringVar(value="192k")
        ctk.CTkComboBox(r4, variable=self.audio_var, values=["320k", "256k", "192k", "128k", "96k", "Mute (-an)"],
                        state="readonly", width=130).pack(side="left")

        r5 = ctk.CTkFrame(right, fg_color="transparent")
        r5.pack(fill="x", padx=8, pady=4)
        ctk.CTkLabel(r5, text="Trim (Start/End):", width=110, anchor="w").pack(side="left")
        self.trim_start = ctk.StringVar()
        self.trim_end = ctk.StringVar()
        ctk.CTkEntry(r5, textvariable=self.trim_start, placeholder_text="00:00:00", width=80).pack(side="left")
        ctk.CTkLabel(r5, text=" to ").pack(side="left")
        ctk.CTkEntry(r5, textvariable=self.trim_end, placeholder_text="End", width=80).pack(side="left")

        self.same_dir_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(right, text="Save next to original file", variable=self.same_dir_var,
                        command=self._toggle_out_dir).pack(anchor="w", padx=8, pady=(8, 2))
        o_row = ctk.CTkFrame(right, fg_color="transparent")
        o_row.pack(fill="x", padx=8, pady=2)
        self.out_dir_var = ctk.StringVar()
        self.out_entry = ctk.CTkEntry(o_row, textvariable=self.out_dir_var, state="disabled")
        self.out_entry.pack(side="left", fill="x", expand=True)
        self.out_btn = ctk.CTkButton(o_row, text="Browse", width=70, state="disabled", command=self.pick_out_dir)
        self.out_btn.pack(side="left", padx=(6, 0))

        ctk.CTkButton(right, text="Start Conversion", height=38,
                      font=ctk.CTkFont(size=14, weight="bold"), command=self.start_convert).pack(fill="x", padx=8, pady=(12, 6))

    def _on_quality_slide(self, val):
        v = int(val)
        crf = quality_to_crf(v)
        tier = "Archival" if v >= 90 else "High" if v >= 70 else "Balanced" if v >= 45 else "Compact"
        self.qual_lbl.configure(text=f"{v}% ({tier} · CRF {crf})")

    def _toggle_out_dir(self):
        st = "disabled" if self.same_dir_var.get() else "normal"
        self.out_entry.configure(state=st)
        self.out_btn.configure(state=st)

    def pick_out_dir(self):
        d = filedialog.askdirectory()
        if d:
            self.out_dir_var.set(d)

    def add_files(self):
        for f in filedialog.askopenfilenames(title="Select media files"):
            if f not in self.files:
                self.files.append(f)
                self.listbox.insert("end", f)

    def remove_selected(self):
        for i in reversed(self.listbox.curselection()):
            self.listbox.delete(i)
            del self.files[i]

    def clear_files(self):
        self.listbox.delete(0, "end")
        self.files.clear()

    def start_convert(self):
        if not self.files:
            messagebox.showinfo("No files", "Add at least one file first.")
            return
        if not self.same_dir_var.get() and not self.out_dir_var.get():
            messagebox.showinfo("Output folder", "Choose an output folder.")
            return
        if not self.app.begin_job():
            return
        cfg = {
            "files": list(self.files),
            "fmt": self.fmt_var.get(),
            "codec": self.codec_var.get(),
            "use_gpu": self.use_gpu_var.get(),
            "quality": self.qual_var.get(),
            "res": self.res_var.get(),
            "audio": self.audio_var.get(),
            "trim_s": parse_time_to_sec(self.trim_start.get()),
            "trim_e": parse_time_to_sec(self.trim_end.get()),
            "target_mb": float(self.target_mb_var.get()) if self.target_mb_enabled.get() else None,
            "out_dir": None if self.same_dir_var.get() else self.out_dir_var.get(),
        }
        threading.Thread(target=self._worker, args=(cfg,), daemon=True).start()

    def _worker(self, cfg: dict):
        files = cfg["files"]
        total = len(files)
        fmt = cfg["fmt"]
        hw = self.app.gpu_encoders[0] if (cfg["use_gpu"] and self.app.gpu_encoders) else None

        for idx, src in enumerate(files, 1):
            if self.app.cancel_flag:
                break
            folder = cfg["out_dir"] or os.path.dirname(src)
            name = os.path.splitext(os.path.basename(src))[0]
            dst = unique_path(os.path.join(folder, f"{name}.{fmt}"))
            full_dur = get_duration(src)
            s_t, e_t = cfg["trim_s"], cfg["trim_e"]
            eff_dur = max(0.1, (e_t if e_t else full_dur) - (s_t or 0.0)) if full_dur > 0 else 0.0

            label = f"[{idx}/{total}] Converting {os.path.basename(src)}"
            self.app.q.put(("status", label))
            self.app.q.put(("file_prog", 0.0))
            self.app.q.put(("batch_prog", (idx - 1, total)))

            trim_args = (["-ss", str(s_t)] if s_t is not None else []) + (["-to", str(e_t)] if e_t is not None else [])
            vf = [f"scale=-2:{cfg['res'].replace('p', '')}"] if (cfg["res"] != "Original" and fmt not in AUDIO_FORMATS) else []

            if fmt in IMAGE_FORMATS:
                q_jpg = max(2, min(31, round(31 - (cfg["quality"] / 100.0) * 29)))
                extra = ["-frames:v", "1"] + (["-q:v", str(q_jpg)] if fmt == "jpg" else
                                               ["-quality", str(cfg["quality"])] if fmt == "webp" else [])
            elif fmt == "gif":
                vf.insert(0, "fps=14")
                if cfg["res"] == "Original":
                    vf.append("scale=480:-2:flags=lanczos")
                extra = ["-loop", "0", "-an"]
            elif fmt in AUDIO_FORMATS:
                ab = "192k" if cfg["audio"] == "Mute (-an)" else cfg["audio"]
                cmap = {
                    "mp3": ["-vn", "-c:a", "libmp3lame", "-b:a", ab],
                    "wav": ["-vn", "-c:a", "pcm_s16le"],
                    "aac": ["-vn", "-c:a", "aac", "-b:a", ab],
                    "ogg": ["-vn", "-c:a", "libvorbis", "-b:a", ab],
                    "flac": ["-vn", "-c:a", "flac"],
                }
                extra = cmap[fmt]
            else:
                audio_args = ["-an"] if cfg["audio"] == "Mute (-an)" else [
                    "-c:a", "libopus" if fmt == "webm" else ("libmp3lame" if fmt == "avi" else "aac"),
                    "-b:a", cfg["audio"]
                ]
                if cfg["target_mb"] and eff_dur > 0 and fmt in ("mp4", "mkv"):
                    target_bits = cfg["target_mb"] * 8 * 1024 * 1024 * 0.95
                    a_bps = 0 if cfg["audio"] == "Mute (-an)" else int(cfg["audio"].replace("k", "")) * 1000
                    v_bps = max(60_000, int((target_bits / eff_dur) - a_bps))
                    v_args = ["-c:v", "libx264", "-preset", "medium", "-b:v", str(v_bps),
                              "-maxrate", str(int(v_bps * 1.4)), "-bufsize", str(v_bps * 2)]
                else:
                    v_args = build_video_codec_args(cfg["codec"], fmt, cfg["quality"], hw)
                extra = v_args + audio_args + (["-movflags", "+faststart"] if fmt == "mp4" else [])

            cmd = ["ffmpeg", "-y", "-loglevel", "error", "-nostats", "-progress", "pipe:1",
                   *trim_args, "-i", src, *(["-vf", ",".join(vf)] if vf else []), *extra, dst]
            code, tail = self.app.run_ffmpeg(cmd, eff_dur, label=label)
            if self.app.cancel_flag:
                if os.path.exists(dst):
                    os.remove(dst)
                self.app.q.put(("log", f"Cancelled: {os.path.basename(src)}"))
                break
            if code == 0:
                self.app.q.put(("file_prog", 1.0))
                self.app.q.put(("log", f"Done: {dst}"))
            else:
                self.app.q.put(("log", f"FAILED: {os.path.basename(src)}\n" + "\n".join(tail[-5:])))
            self.app.q.put(("batch_prog", (idx, total)))
        self.app.q.put(("finished", None))