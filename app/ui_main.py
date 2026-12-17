import logging
import queue
import shutil
import subprocess
import threading
import time
from tkinter import filedialog, messagebox
import customtkinter as ctk

from app.config import NO_WINDOW
from app.media_engine import detect_gpu_encoders, has_working_cuda12
from app.tabs.tab_ai_subs import AiSubsTab
from app.tabs.tab_convert import ConvertTab
from app.tabs.tab_merge import MergeTab
from app.tabs.tab_setup import SetupTab
from app.tabs.tab_sub_tools import SubToolsTab
from app.utils import fmt_eta, parse_time_to_sec


class MediaStudioApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title("Media Studio Pro (FFmpeg + GPU + AI Subtitles)")
        self.geometry("980x790")
        self.minsize(880, 690)

        self.q = queue.Queue()
        self.proc = None
        self.running = False
        self.cancel_flag = False
        self.ffmpeg_ready = False
        self.whisper_ready = False
        self.has_cuda = False
        self.busy_active = False
        self.busy_start = 0.0
        self.gpu_encoders: list[tuple[str, str, str]] = []

        self._build_ui()
        self.poll()
        threading.Thread(target=self._startup_init_worker, daemon=True).start()

    def _build_ui(self):
        hdr = ctk.CTkFrame(self, corner_radius=0, height=48)
        hdr.pack(fill="x")
        ctk.CTkLabel(hdr, text="  Media Studio Pro", font=ctk.CTkFont(size=18, weight="bold")).pack(side="left", pady=8)
        self.gpu_badge = ctk.CTkLabel(hdr, text="Initializing Engine...", text_color="#f59e0b",
                                      font=ctk.CTkFont(size=12, weight="bold"))
        self.gpu_badge.pack(side="right", padx=16)

        self.tabs = ctk.CTkTabview(self)
        self.tabs.pack(fill="both", expand=True, padx=12, pady=(6, 4))

        self.convert_tab = ConvertTab(self, self.tabs.add("Convert & Compress"))
        self.ai_tab = AiSubsTab(self, self.tabs.add("AI Subtitles (Whisper)"))
        self.sub_tools_tab = SubToolsTab(self, self.tabs.add("Subtitle Burn / Mux / Extract"))
        self.merge_tab = MergeTab(self, self.tabs.add("Merge Clips"))
        self.setup_tab = SetupTab(self, self.tabs.add("Models & Updates"))

        bot = ctk.CTkFrame(self)
        bot.pack(fill="x", padx=12, pady=(0, 10))

        p_row1 = ctk.CTkFrame(bot, fg_color="transparent")
        p_row1.pack(fill="x", padx=10, pady=(8, 2))
        self.status_lbl = ctk.CTkLabel(p_row1, text="Starting up...", anchor="w")
        self.status_lbl.pack(side="left", fill="x", expand=True)
        self.file_pct_lbl = ctk.CTkLabel(p_row1, text="0%", width=75, anchor="e")
        self.file_pct_lbl.pack(side="right")

        self.file_prog = ctk.CTkProgressBar(bot, height=12)
        self.file_prog.set(0)
        self.file_prog.pack(fill="x", padx=10, pady=2)

        p_row2 = ctk.CTkFrame(bot, fg_color="transparent")
        p_row2.pack(fill="x", padx=10, pady=(4, 2))
        ctk.CTkLabel(p_row2, text="Overall Batch Progress", font=ctk.CTkFont(size=11), text_color="gray").pack(side="left")
        self.batch_pct_lbl = ctk.CTkLabel(p_row2, text="0/0", font=ctk.CTkFont(size=11), text_color="gray")
        self.batch_pct_lbl.pack(side="right")

        self.batch_prog = ctk.CTkProgressBar(bot, height=8, progress_color="#10b981")
        self.batch_prog.set(0)
        self.batch_prog.pack(fill="x", padx=10, pady=(0, 6))

        ctrl = ctk.CTkFrame(bot, fg_color="transparent")
        ctrl.pack(fill="x", padx=10, pady=(0, 6))
        self.cancel_btn = ctk.CTkButton(ctrl, text="Cancel Current Task", fg_color="#dc2626",
                                        hover_color="#991b1b", state="disabled", command=self.cancel_task)
        self.cancel_btn.pack(side="right")

        self.log_box = ctk.CTkTextbox(bot, height=95, font=ctk.CTkFont(family="Consolas", size=11))
        self.log_box.pack(fill="x", padx=10, pady=(0, 8))
        self.log_box.configure(state="disabled")

    # ---------- Shared Controller Methods ----------

    def pick_file(self, target_var: ctk.StringVar):
        f = filedialog.askopenfilename()
        if f:
            target_var.set(f)

    def write_log(self, msg: str):
        logging.info(msg)
        self.log_box.configure(state="normal")
        self.log_box.insert("end", msg + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def begin_job(self, require_ffmpeg: bool = True) -> bool:
        if require_ffmpeg and not self.ffmpeg_ready:
            messagebox.showinfo("Initializing", "FFmpeg is still initializing. Watch the status bar below.")
            return False
        if self.running:
            messagebox.showinfo("Busy", "A task is already running.")
            return False
        self.running = True
        self.cancel_flag = False
        self.cancel_btn.configure(state="normal")
        self.q.put(("busy_bar", False))
        self.file_prog.set(0)
        self.batch_prog.set(0)
        self.file_pct_lbl.configure(text="0%")
        return True

    def cancel_task(self):
        self.cancel_flag = True
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()

    def send_subs_to_studio(self, vid_path: str, srt_path: str):
        self.sub_tools_tab.load_from_ai(vid_path, srt_path)
        self.tabs.set("Subtitle Burn / Mux / Extract")

    def run_ffmpeg(self, cmd: list[str], duration: float, label: str = "Processing",
                   cwd: str | None = None) -> tuple[int, list[str]]:
        tail = []
        start_t = time.monotonic()
        last_ui = 0.0

        self.proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, errors="replace", cwd=cwd, creationflags=NO_WINDOW
        )
        for line in self.proc.stdout:
            line = line.strip()
            sec = None
            if line.startswith("out_time="):
                sec = parse_time_to_sec(line.split("=", 1)[1])
            elif line.startswith("out_time_us="):
                try:
                    sec = int(line.split("=", 1)[1]) / 1_000_000
                except ValueError:
                    pass

            if sec is not None and duration > 0:
                now = time.monotonic()
                if now - last_ui >= 0.15:
                    last_ui = now
                    pct = min(0.99, sec / duration)
                    elapsed = max(0.1, now - start_t)
                    spd = sec / elapsed
                    eta = fmt_eta((duration - sec) / spd) if spd > 0.01 else "--:--"
                    self.q.put(("file_prog", pct))
                    self.q.put(("status", f"{label} · {spd:.1f}x · ETA {eta}"))
            elif "=" not in line and line:
                tail.append(line)
        code = self.proc.wait()
        self.proc = None
        return code, tail

    def _startup_init_worker(self):
        self.q.put(("busy_bar", True))
        if not shutil.which("ffmpeg"):
            self.q.put(("status", "Step 1/3: Downloading portable FFmpeg (~90 MB, first run only)..."))
            self.q.put(("log", "FFmpeg not found on PATH. Downloading via static-ffmpeg..."))
        else:
            self.q.put(("status", "Step 1/3: Checking FFmpeg..."))

        try:
            import static_ffmpeg
            static_ffmpeg.add_paths(weak=True)
            ff = shutil.which("ffmpeg")
            if ff:
                self.q.put(("ffmpeg_ready", ff))
                self.q.put(("log", f"FFmpeg ready: {ff}"))
            else:
                self.q.put(("ffmpeg_failed", "FFmpeg binary not found."))
        except Exception as e:
            self.q.put(("ffmpeg_failed", f"FFmpeg setup error: {e}"))

        if shutil.which("ffmpeg"):
            self.q.put(("status", "Step 2/3: Probing GPU hardware video encoders..."))
            self.q.put(("gpu_found", detect_gpu_encoders()))

        self.q.put(("status", "Step 3/3: Loading AI Whisper engine & checking CUDA 12 DLLs..."))
        try:
            import faster_whisper  # noqa: F401
            self.q.put(("whisper_ready", (True, has_working_cuda12(), "")))
        except Exception as e:
            self.q.put(("whisper_ready", (False, False, str(e))))

        self.q.put(("busy_bar", False))
        self.q.put(("status", "Ready"))

    # ---------- Queue Polling ----------

    def poll(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "busy_bar":
                    if val:
                        self.busy_active = True
                        self.busy_start = time.monotonic()
                        self.file_prog.configure(mode="indeterminate")
                        self.file_prog.start()
                        self.file_pct_lbl.configure(text="00:00")
                    else:
                        self.busy_active = False
                        self.file_prog.stop()
                        self.file_prog.configure(mode="determinate")
                        self.file_prog.set(0)
                        self.file_pct_lbl.configure(text="0%")
                elif kind == "ffmpeg_ready":
                    self.ffmpeg_ready = True
                    self.setup_tab.ff_path_lbl.configure(text=f"FFmpeg binary:\n{val}", text_color="#10b981")
                elif kind == "ffmpeg_failed":
                    self.setup_tab.ff_path_lbl.configure(text=f"FFmpeg error:\n{val}", text_color="#ef4444")
                    self.write_log(val)
                elif kind == "gpu_found":
                    self.gpu_encoders = val
                    if val:
                        self.gpu_badge.configure(text=f"GPU Ready: {', '.join(v[0] for v in val)}", text_color="#10b981")
                    else:
                        self.gpu_badge.configure(text="GPU Not Detected (CPU Mode)", text_color="#9ca3af")
                        self.convert_tab.use_gpu_var.set(False)
                        self.convert_tab.gpu_chk.configure(state="disabled")
                elif kind == "whisper_ready":
                    ok, cuda, err = val
                    self.whisper_ready = ok
                    self.has_cuda = cuda
                    if ok:
                        mode_txt = "NVIDIA CUDA 12 GPU" if cuda else "CPU (int8) · Safe Mode"
                        self.ai_tab.ai_status_lbl.configure(
                            text=f"Whisper Ready · Compute: {mode_txt}", text_color="#10b981"
                        )
                        self.setup_tab.cuda_lbl.configure(
                            text="Whisper CUDA 12 GPU: Ready (10x speed)" if cuda
                            else "Whisper CUDA 12 GPU: Not installed (CPU mode active)",
                            text_color="#10b981" if cuda else "#9ca3af"
                        )
                    else:
                        self.ai_tab.ai_status_lbl.configure(text=f"Whisper load error: {err}", text_color="#ef4444")
                        self.write_log(f"Whisper error: {err}")
                elif kind == "status":
                    self.status_lbl.configure(text=val)
                elif kind == "file_prog":
                    if self.busy_active:
                        self.busy_active = False
                        self.file_prog.stop()
                        self.file_prog.configure(mode="determinate")
                    self.file_prog.set(val)
                    self.file_pct_lbl.configure(text=f"{int(val * 100)}%")
                elif kind == "batch_prog":
                    done, tot = val
                    self.batch_prog.set(done / tot if tot else 0)
                    self.batch_pct_lbl.configure(text=f"{done}/{tot}")
                elif kind == "srt_append":
                    self.ai_tab.srt_editor.insert("end", val)
                    self.ai_tab.srt_editor.see("end")
                elif kind == "refresh_models":
                    self.setup_tab.refresh_model_list()
                elif kind == "update_log":
                    self.setup_tab.update_box.insert("end", val)
                    self.setup_tab.update_box.see("end")
                elif kind == "log":
                    self.write_log(val)
                elif kind == "finished":
                    self.busy_active = False
                    self.running = False
                    self.cancel_btn.configure(state="disabled")
                    self.status_lbl.configure(text="Cancelled" if self.cancel_flag else "Finished")
        except queue.Empty:
            pass

        if self.busy_active:
            el = int(time.monotonic() - self.busy_start)
            m, s = divmod(el, 60)
            self.file_pct_lbl.configure(text=f"{m:02d}:{s:02d}")

        self.after(100, self.poll)