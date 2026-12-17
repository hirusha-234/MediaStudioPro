import json
import os
import platform
import shutil
import subprocess
import sys
import threading
import customtkinter as ctk

from app.config import (
    APP_VERSION, CUDA_PACKAGES, DATA_DIR, IS_FROZEN, MODELS_DIR,
    NO_WINDOW, REQUIRED_PACKAGES, WHISPER_MODELS, load_hf_token, save_hf_token
)
from app.media_engine import has_working_cuda12
from app.model_manager import download_whisper_model_with_progress
from app.utils import folder_size_mb, is_model_installed, model_local_path


class SetupTab:
    def __init__(self, app, parent):
        self.app = app
        self.model_status_labels: dict[str, ctk.CTkLabel] = {}

        parent.grid_columnconfigure(0, weight=1)
        parent.grid_columnconfigure(1, weight=1)
        parent.grid_rowconfigure(0, weight=1)

        # Left: AI Models
        left = ctk.CTkScrollableFrame(parent)
        left.grid(row=0, column=0, sticky="nsew", padx=(4, 6), pady=4)
        ctk.CTkLabel(left, text="AI Whisper Model Manager", font=ctk.CTkFont(size=14, weight="bold")).pack(anchor="w", padx=8, pady=(6, 2))
        ctk.CTkLabel(left, text=f"Folder: {MODELS_DIR}", font=ctk.CTkFont(size=11), text_color="gray").pack(anchor="w", padx=8, pady=(0, 8))

        for name, desc in WHISPER_MODELS:
            card = ctk.CTkFrame(left)
            card.pack(fill="x", padx=8, pady=4)
            info = ctk.CTkFrame(card, fg_color="transparent")
            info.pack(side="left", fill="x", expand=True, padx=8, pady=6)
            ctk.CTkLabel(info, text=f"{name}  ({desc})", font=ctk.CTkFont(weight="bold")).pack(anchor="w")
            st = ctk.CTkLabel(info, text="Checking...", font=ctk.CTkFont(size=11))
            st.pack(anchor="w")
            self.model_status_labels[name] = st

            btns = ctk.CTkFrame(card, fg_color="transparent")
            btns.pack(side="right", padx=8)
            ctk.CTkButton(btns, text="Download / Update", width=130,
                          command=lambda m=name: self.start_model_download(m)).pack(side="top", pady=2)

        # Right: System, HF Token, Diagnostics & Updates
        right = ctk.CTkFrame(parent)
        right.grid(row=0, column=1, sticky="nsew", padx=(6, 4), pady=4)
        ctk.CTkLabel(right, text="System, GPU AI & Updates", font=ctk.CTkFont(size=14, weight="bold")).pack(anchor="w", padx=10, pady=(10, 4))

        self.ff_path_lbl = ctk.CTkLabel(right, text="FFmpeg binary:\nChecking...",
                                        justify="left", font=ctk.CTkFont(size=11), text_color="#f59e0b")
        self.ff_path_lbl.pack(anchor="w", padx=10, pady=4)

        self.cuda_lbl = ctk.CTkLabel(right, text="Whisper CUDA 12 GPU: Checking...",
                                     font=ctk.CTkFont(size=11), text_color="#f59e0b")
        self.cuda_lbl.pack(anchor="w", padx=10, pady=(0, 6))

        # HF Token Box
        hf_box = ctk.CTkFrame(right)
        hf_box.pack(fill="x", padx=10, pady=(2, 8))
        ctk.CTkLabel(hf_box, text="Hugging Face Access Token (optional · saved in config.json):",
                     font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", padx=8, pady=(6, 2))
        hf_row = ctk.CTkFrame(hf_box, fg_color="transparent")
        hf_row.pack(fill="x", padx=8, pady=(0, 8))
        self.hf_token_var = ctk.StringVar(value=load_hf_token())
        self.hf_entry = ctk.CTkEntry(hf_row, textvariable=self.hf_token_var, show="*", placeholder_text="hf_...")
        self.hf_entry.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(hf_row, text="Show", width=55, fg_color="#4b5563",
                      command=self._toggle_hf_vis).pack(side="left", padx=4)
        ctk.CTkButton(hf_row, text="Save Token", width=90,
                      command=self._save_hf_token_ui).pack(side="left")

        u_btns = ctk.CTkFrame(right, fg_color="transparent")
        u_btns.pack(fill="x", padx=10, pady=4)
        ctk.CTkButton(u_btns, text="Check Updates", width=110, command=self.check_package_updates).pack(side="left")
        ctk.CTkButton(u_btns, text="Upgrade Core", width=110, fg_color="#7c3aed",
                      command=lambda: self._run_pip_install(REQUIRED_PACKAGES, "Upgrading core packages")).pack(side="left", padx=6)
        ctk.CTkButton(u_btns, text="Install CUDA 12 GPU (~700 MB)", fg_color="#059669", hover_color="#047857",
                      command=lambda: self._run_pip_install(CUDA_PACKAGES, "Installing NVIDIA CUDA 12 + cuDNN 9", True)).pack(side="left")

        d_btns = ctk.CTkFrame(right, fg_color="transparent")
        d_btns.pack(fill="x", padx=10, pady=(2, 4))
        ctk.CTkButton(d_btns, text="Open App Data Folder", width=150, fg_color="#374151",
                      command=self.open_data_folder).pack(side="left")
        ctk.CTkButton(d_btns, text="Copy Diagnostics", width=130, fg_color="#374151",
                      command=self.copy_diagnostics).pack(side="left", padx=6)

        self.update_box = ctk.CTkTextbox(right, font=ctk.CTkFont(family="Consolas", size=11))
        self.update_box.pack(fill="both", expand=True, padx=10, pady=(4, 10))
        self.update_box.insert("end", f"Media Studio Pro v{APP_VERSION} · Data folder: {DATA_DIR}\n")

        self.refresh_model_list()

    def _toggle_hf_vis(self):
        self.hf_entry.configure(show="" if self.hf_entry.cget("show") == "*" else "*")

    def _save_hf_token_ui(self):
        tok = self.hf_token_var.get().strip()
        save_hf_token(tok)
        self.app.write_log("Hugging Face token saved locally to config.json." if tok else "Hugging Face token cleared.")

    def refresh_model_list(self):
        for name, _ in WHISPER_MODELS:
            lbl = self.model_status_labels[name]
            if is_model_installed(name):
                mb = folder_size_mb(model_local_path(name))
                lbl.configure(text=f"Installed locally ({mb:.0f} MB)", text_color="#10b981")
            else:
                lbl.configure(text="Not downloaded", text_color="#9ca3af")

    def open_data_folder(self):
        if os.name == "nt":
            os.startfile(DATA_DIR)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", DATA_DIR])
        else:
            subprocess.Popen(["xdg-open", DATA_DIR])

    def copy_diagnostics(self):
        info = (
            f"App Version: {APP_VERSION} (Packaged={IS_FROZEN})\n"
            f"OS: {platform.platform()}\n"
            f"Python: {sys.version.split()[0]}\n"
            f"FFmpeg: {shutil.which('ffmpeg')}\n"
            f"GPU Encoders: {[g[0] for g in self.app.gpu_encoders]}\n"
            f"Whisper CUDA 12 Ready: {self.app.has_cuda}\n"
            f"Data Dir: {DATA_DIR}\n"
        )
        self.app.clipboard_clear()
        self.app.clipboard_append(info)
        self.update_box.insert("end", "\nCopied Diagnostics to Clipboard:\n" + info)
        self.update_box.see("end")

    def start_model_download(self, model_name: str):
        if not self.app.begin_job(require_ffmpeg=False):
            return
        threading.Thread(target=self._download_worker, args=(model_name,), daemon=True).start()

    def _download_worker(self, model_name: str):
        target = model_local_path(model_name)
        self.app.q.put(("log", f"Downloading model '{model_name}' into {target}..."))
        try:
            ok = download_whisper_model_with_progress(
                model_name, target, self.app.q, lambda: self.app.cancel_flag
            )
            self.app.q.put(("busy_bar", False))
            if ok and not self.app.cancel_flag:
                self.app.q.put(("file_prog", 1.0))
                self.app.q.put(("batch_prog", (1, 1)))
                self.app.q.put(("log", f"Model '{model_name}' ready in {target}"))
                self.app.q.put(("refresh_models", None))
            elif self.app.cancel_flag:
                self.app.q.put(("log", f"Download cancelled for '{model_name}'."))
        except Exception as e:
            self.app.q.put(("busy_bar", False))
            self.app.q.put(("log", f"Model download failed: {e}"))
        self.app.q.put(("finished", None))

    def check_package_updates(self):
        if IS_FROZEN:
            self.update_box.insert("end", "Packaged executable — pip updates disabled.\n")
            return
        self.update_box.delete("1.0", "end")
        self.update_box.insert("end", "Checking PyPI for package updates...\n")

        def worker():
            self.app.q.put(("busy_bar", True))
            self.app.q.put(("status", "Checking PyPI for updates..."))
            try:
                r = subprocess.run(
                    [sys.executable, "-m", "pip", "list", "--outdated", "--format=json"],
                    capture_output=True, text=True, creationflags=NO_WINDOW, timeout=30
                )
                items = json.loads(r.stdout or "[]")
                core = {p.lower().replace("_", "-") for p in REQUIRED_PACKAGES + CUDA_PACKAGES}
                relevant = [x for x in items if x["name"].lower().replace("_", "-") in core]
                msg = "All core packages are up to date!\n" if not relevant else (
                    "Updates available:\n" + "\n".join(
                        f"  • {x['name']}: {x['version']} -> {x['latest_version']}" for x in relevant
                    ) + "\n"
                )
            except Exception as e:
                msg = f"Update check failed: {e}\n"
            self.app.q.put(("busy_bar", False))
            self.app.q.put(("status", "Ready"))
            self.app.q.put(("update_log", msg))

        threading.Thread(target=worker, daemon=True).start()

    def _run_pip_install(self, pkgs: list[str], title: str, check_cuda_after: bool = False):
        if IS_FROZEN:
            self.update_box.insert("end", "Packaged executable — pip install disabled.\n")
            return
        if not self.app.begin_job(require_ffmpeg=False):
            return
        self.update_box.insert("end", f"\n{title}...\n")

        def worker():
            self.app.q.put(("busy_bar", True))
            self.app.q.put(("status", f"{title}..."))
            env = {**os.environ, "PYTHONUNBUFFERED": "1", "PIP_PROGRESS_BAR": "off"}
            cmd = [sys.executable, "-m", "pip", "install", "--upgrade", *pkgs]
            self.app.proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, errors="replace", env=env, creationflags=NO_WINDOW
            )
            for line in self.app.proc.stdout:
                self.app.q.put(("update_log", line))
            code = self.app.proc.wait()
            self.app.proc = None
            self.app.q.put(("busy_bar", False))

            if code == 0:
                self.app.q.put(("file_prog", 1.0))
                self.app.q.put(("update_log", "\nCompleted successfully!\n"))
                if check_cuda_after:
                    cuda_ok = has_working_cuda12()
                    self.app.q.put(("whisper_ready", (True, cuda_ok, "")))
            else:
                self.app.q.put(("update_log", "\nInstall failed.\n"))
            self.app.q.put(("finished", None))

        threading.Thread(target=worker, daemon=True).start()