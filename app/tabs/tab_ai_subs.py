import os
import tempfile
import threading
import time
from tkinter import filedialog, messagebox
import customtkinter as ctk

from app.config import WHISPER_MODELS
from app.model_manager import download_whisper_model_with_progress
from app.utils import fmt_eta, fmt_srt_time, get_duration, is_model_installed, model_local_path


class AiSubsTab:
    def __init__(self, app, parent):
        self.app = app

        top = ctk.CTkFrame(parent)
        top.pack(fill="x", padx=6, pady=6)

        self.ai_status_lbl = ctk.CTkLabel(top, text="Loading AI Whisper Engine...", text_color="#f59e0b",
                                          font=ctk.CTkFont(weight="bold"))
        self.ai_status_lbl.pack(anchor="w", padx=10, pady=(6, 2))

        f_row = ctk.CTkFrame(top, fg_color="transparent")
        f_row.pack(fill="x", padx=10, pady=4)
        self.ai_src_var = ctk.StringVar()
        ctk.CTkEntry(f_row, textvariable=self.ai_src_var, placeholder_text="Choose video or audio file to transcribe...").pack(side="left", fill="x", expand=True)
        ctk.CTkButton(f_row, text="Browse Media", width=110,
                      command=lambda: self.app.pick_file(self.ai_src_var)).pack(side="left", padx=(6, 0))

        opt = ctk.CTkFrame(top, fg_color="transparent")
        opt.pack(fill="x", padx=10, pady=6)

        ctk.CTkLabel(opt, text="Model:").pack(side="left")
        self.wh_model = ctk.StringVar(value="small")
        ctk.CTkComboBox(opt, variable=self.wh_model, values=[m[0] for m in WHISPER_MODELS],
                        state="readonly", width=140).pack(side="left", padx=(4, 12))

        ctk.CTkLabel(opt, text="Language:").pack(side="left")
        self.wh_lang = ctk.StringVar(value="auto")
        ctk.CTkComboBox(opt, variable=self.wh_lang,
                        values=["auto", "en", "es", "fr", "de", "it", "pt", "ja", "ko", "zh", "hi", "ta", "si", "ar"],
                        width=85).pack(side="left", padx=(4, 12))

        ctk.CTkLabel(opt, text="Task:").pack(side="left")
        self.wh_task = ctk.StringVar(value="transcribe")
        ctk.CTkComboBox(opt, variable=self.wh_task, values=["transcribe", "translate"],
                        state="readonly", width=110).pack(side="left", padx=(4, 10))

        ctk.CTkButton(opt, text="Generate Subtitles", command=self.start_transcribe).pack(side="right")

        m_row = ctk.CTkFrame(top, fg_color="transparent")
        m_row.pack(fill="x", padx=10, pady=(0, 6))
        ctk.CTkLabel(m_row, text="Custom Local Model (optional):", font=ctk.CTkFont(size=11), text_color="gray").pack(side="left")
        self.custom_model_var = ctk.StringVar()
        ctk.CTkEntry(m_row, textvariable=self.custom_model_var, placeholder_text="Leave empty to auto-use/download selected model", height=26).pack(side="left", fill="x", expand=True, padx=6)
        ctk.CTkButton(m_row, text="Browse Folder", width=100, height=26, fg_color="#4b5563",
                      command=self._pick_custom_model).pack(side="left")

        mid = ctk.CTkFrame(parent)
        mid.pack(fill="both", expand=True, padx=6, pady=(0, 6))
        hdr = ctk.CTkFrame(mid, fg_color="transparent")
        hdr.pack(fill="x", padx=10, pady=(6, 2))
        ctk.CTkLabel(hdr, text="Generated Subtitles (Editable SRT):", font=ctk.CTkFont(weight="bold")).pack(side="left")
        ctk.CTkButton(hdr, text="Export .SRT", width=90, command=lambda: self.export_subs("srt")).pack(side="right", padx=3)
        ctk.CTkButton(hdr, text="Export .VTT", width=90, command=lambda: self.export_subs("vtt")).pack(side="right", padx=3)
        ctk.CTkButton(hdr, text="Export .TXT", width=90, command=lambda: self.export_subs("txt")).pack(side="right", padx=3)
        ctk.CTkButton(hdr, text="Send to Burn/Mux Tab →", width=160, fg_color="#7c3aed",
                      command=self.send_to_studio).pack(side="right", padx=8)

        self.srt_editor = ctk.CTkTextbox(mid, font=ctk.CTkFont(family="Consolas", size=12))
        self.srt_editor.pack(fill="both", expand=True, padx=10, pady=(2, 8))

    def _pick_custom_model(self):
        d = filedialog.askdirectory(title="Select local CTranslate2 Whisper model folder (containing model.bin)")
        if d:
            self.custom_model_var.set(d)

    def start_transcribe(self):
        if not self.app.whisper_ready:
            messagebox.showinfo("Loading", "AI Whisper engine is still loading (or failed). Check the status/log below.")
            return
        src = self.ai_src_var.get().strip()
        if not src or not os.path.exists(src):
            messagebox.showinfo("Select File", "Choose a valid video or audio file first.")
            return
        if not self.app.begin_job():
            return
        self.srt_editor.delete("1.0", "end")
        threading.Thread(
            target=self._worker,
            args=(src, self.wh_model.get(), self.wh_lang.get(), self.wh_task.get(), self.custom_model_var.get().strip()),
            daemon=True
        ).start()

    def _worker(self, src: str, model_size: str, lang: str, task: str, custom_dir: str):
        tmp_pcm = os.path.join(tempfile.gettempdir(), f"whisper_pcm_{os.getpid()}.f32")
        try:
            import numpy as np
            from faster_whisper import WhisperModel

            if custom_dir:
                model_path = custom_dir
            else:
                model_path = model_local_path(model_size)
                if not is_model_installed(model_size):
                    self.app.q.put(("log", f"Downloading Whisper model '{model_size}' to {model_path}..."))
                    ok = download_whisper_model_with_progress(
                        model_size, model_path, self.app.q, lambda: self.app.cancel_flag
                    )
                    if not ok or self.app.cancel_flag:
                        self.app.q.put(("log", "Model download cancelled."))
                        self.app.q.put(("finished", None))
                        return
                    self.app.q.put(("refresh_models", None))

            src_dur = get_duration(src)
            ext_label = f"Extracting 16kHz audio ({os.path.basename(src)})"
            self.app.q.put(("file_prog", 0.0))
            self.app.q.put(("status", ext_label))
            cmd = [
                "ffmpeg", "-y", "-loglevel", "error", "-nostats", "-progress", "pipe:1",
                "-i", src, "-vn", "-acodec", "pcm_f32le", "-ac", "1", "-ar", "16000", "-f", "f32le", tmp_pcm
            ]
            code, tail = self.app.run_ffmpeg(cmd, src_dur, label=ext_label)
            if self.app.cancel_flag:
                self.app.q.put(("log", "Transcription cancelled."))
                self.app.q.put(("finished", None))
                return
            if code != 0 or not os.path.isfile(tmp_pcm):
                raise RuntimeError("Audio extraction failed:\n" + "\n".join(tail[-5:]))

            audio_np = np.fromfile(tmp_pcm, dtype=np.float32)
            if audio_np.size == 0:
                raise RuntimeError("No audio stream found in this media file.")

            seg_iter, info, first_seg = None, None, None
            attempts = [("cuda", "float16"), ("cpu", "int8")] if self.app.has_cuda else [("cpu", "int8")]
            for dev, ctype in attempts:
                try:
                    self.app.q.put(("busy_bar", True))
                    self.app.q.put(("status", f"Loading '{os.path.basename(model_path)}' on {dev.upper()}..."))
                    model = WhisperModel(model_path, device=dev, compute_type=ctype, local_files_only=True)
                    self.app.q.put(("status", f"Starting transcription on {dev.upper()}..."))
                    segments, info = model.transcribe(
                        audio_np, beam_size=5, language=None if lang == "auto" else lang, task=task, vad_filter=True
                    )
                    seg_iter = iter(segments)
                    first_seg = next(seg_iter, None)
                    self.app.q.put(("busy_bar", False))
                    break
                except Exception as cuda_err:
                    self.app.q.put(("busy_bar", False))
                    msg_l = str(cuda_err).lower()
                    if dev == "cuda" and any(k in msg_l for k in ("cublas", "cudnn", "cuda", "dll", "library")):
                        self.app.q.put(("log", f"CUDA unavailable ({cuda_err}) -> falling back to CPU (int8)..."))
                        self.app.q.put(("whisper_ready", (True, False, "")))
                        continue
                    raise

            dur = (audio_np.size / 16000.0) or (info.duration if info else 0) or src_dur or 1.0
            if info:
                self.app.q.put(("log", f"Detected language: {info.language} ({info.language_probability:.0%})"))

            start_t = time.monotonic()
            idx = 0
            if first_seg is not None:
                idx += 1
                self._emit_segment(idx, first_seg, dur, start_t, src)
            for seg in seg_iter:
                if self.app.cancel_flag:
                    self.app.q.put(("log", "Transcription cancelled."))
                    break
                idx += 1
                self._emit_segment(idx, seg, dur, start_t, src)
            else:
                self.app.q.put(("file_prog", 1.0))
                self.app.q.put(("batch_prog", (1, 1)))
                self.app.q.put(("log", "Transcription complete!"))
        except Exception as e:
            self.app.q.put(("busy_bar", False))
            self.app.q.put(("log", f"Transcription error: {e}"))
        finally:
            if os.path.exists(tmp_pcm):
                try:
                    os.remove(tmp_pcm)
                except OSError:
                    pass
        self.app.q.put(("finished", None))

    def _emit_segment(self, idx: int, seg, dur: float, start_t: float, src: str):
        block = f"{idx}\n{fmt_srt_time(seg.start)} --> {fmt_srt_time(seg.end)}\n{seg.text.strip()}\n\n"
        self.app.q.put(("srt_append", block))
        pct = min(0.99, seg.end / dur)
        elapsed = max(0.1, time.monotonic() - start_t)
        spd = seg.end / elapsed
        eta = fmt_eta((dur - seg.end) / spd) if spd > 0.05 else "--:--"
        self.app.q.put(("file_prog", pct))
        self.app.q.put(("status", f"Transcribing {os.path.basename(src)} · {spd:.1f}x · ETA {eta}"))

    def export_subs(self, fmt: str):
        text = self.srt_editor.get("1.0", "end-1c").strip()
        if not text:
            messagebox.showinfo("Empty", "Generate or paste subtitles first.")
            return

        src = self.ai_src_var.get().strip()
        init_dir = os.path.dirname(src) if src and os.path.exists(src) else os.path.expanduser("~")
        base_name = os.path.splitext(os.path.basename(src))[0] if src else "subtitles"

        path = filedialog.asksaveasfilename(
            initialdir=init_dir,
            initialfile=f"{base_name}.{fmt}",
            defaultextension=f".{fmt}",
            filetypes=[(fmt.upper(), f"*.{fmt}")],
        )
        if not path:
            return
        if fmt == "srt":
            out = text
        elif fmt == "vtt":
            out = "WEBVTT\n\n" + "\n".join(line.replace(",", ".") if "-->" in line else line for line in text.splitlines())
        else:
            out = "\n".join(line for line in text.splitlines() if line.strip() and not line.strip().isdigit() and "-->" not in line)
        with open(path, "w", encoding="utf-8") as f:
            f.write(out + "\n")
        self.app.write_log(f"Exported subtitles: {path}")

    def send_to_studio(self):
        text = self.srt_editor.get("1.0", "end-1c").strip()
        if not text:
            messagebox.showinfo("Empty", "Generate subtitles first.")
            return
        src = self.ai_src_var.get().strip()
        base = os.path.splitext(os.path.basename(src))[0] if src else "ai_generated_subs"
        tmp = os.path.join(tempfile.gettempdir(), f"{base}.srt")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        self.app.send_subs_to_studio(src, tmp)