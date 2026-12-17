import importlib.util
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from tkinter import ttk
import urllib.request

from app.config import IS_FROZEN, NO_WINDOW


def ensure_dependencies_ui() -> bool:
    """Install pip (if missing) and required packages before importing CustomTkinter."""
    if IS_FROZEN:
        return True

    check_map = [
        ("customtkinter", "customtkinter"),
        ("faster_whisper", "faster-whisper"),
        ("huggingface_hub", "huggingface_hub"),
        ("static_ffmpeg", "static-ffmpeg"),
        ("numpy", "numpy"),
    ]
    missing = [pkg for mod, pkg in check_map if importlib.util.find_spec(mod) is None]
    if not missing:
        return True

    setup_win = tk.Tk()
    setup_win.title("First-Time Setup — Media Studio Pro")
    setup_win.geometry("620x410")
    setup_win.configure(bg="#111827")

    title_lbl = tk.Label(setup_win, text="Installing Required Components...",
                         fg="#f9fafb", bg="#111827", font=("Segoe UI", 13, "bold"))
    title_lbl.pack(pady=(12, 2))
    tk.Label(setup_win, text=f"Python: {sys.executable}",
             fg="#60a5fa", bg="#111827", font=("Segoe UI", 8)).pack()
    timer_lbl = tk.Label(setup_win, text=f"Packages: {', '.join(missing)} · Elapsed: 00:00",
                         fg="#9ca3af", bg="#111827", font=("Segoe UI", 9))
    timer_lbl.pack(pady=(2, 8))

    pbar = ttk.Progressbar(setup_win, mode="indeterminate")
    pbar.pack(fill="x", padx=14, pady=(0, 8))
    pbar.start(12)

    log = tk.Text(setup_win, bg="#1f2937", fg="#d1d5db", font=("Consolas", 9), wrap="word")
    log.pack(fill="both", expand=True, padx=14, pady=(0, 8))

    close_btn = tk.Button(setup_win, text="Close", command=setup_win.destroy,
                          bg="#374151", fg="#f9fafb", state="disabled")
    close_btn.pack(pady=(0, 10))

    q = queue.Queue()
    result = {"ok": False, "done": False}
    t0 = time.monotonic()

    def run_cmd(cmd):
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "PIP_PROGRESS_BAR": "off"}
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, errors="replace", env=env, creationflags=NO_WINDOW
        )
        for line in proc.stdout:
            q.put(("log", line))
        return proc.wait()

    def worker():
        q.put(("log", "Checking pip...\n"))
        has_pip = subprocess.run(
            [sys.executable, "-m", "pip", "--version"],
            capture_output=True, creationflags=NO_WINDOW
        ).returncode == 0

        if not has_pip:
            q.put(("log", "pip not found — running ensurepip...\n"))
            if run_cmd([sys.executable, "-m", "ensurepip", "--upgrade"]) != 0:
                q.put(("log", "ensurepip unavailable — downloading get-pip.py...\n"))
                gp = os.path.join(tempfile.gettempdir(), "get-pip.py")
                try:
                    urllib.request.urlretrieve("https://bootstrap.pypa.io/get-pip.py", gp)
                    run_cmd([sys.executable, gp])
                except Exception as e:
                    q.put(("log", f"Failed to bootstrap pip: {e}\n"))
                    q.put(("done", False))
                    return
                finally:
                    if os.path.exists(gp):
                        os.remove(gp)

        q.put(("log", f"\nRunning: pip install --upgrade {' '.join(missing)}\n"
                      "Please wait (downloading AI packages can take 1-2 minutes)...\n\n"))
        code = run_cmd([sys.executable, "-m", "pip", "install", "--upgrade", *missing])
        q.put(("done", code == 0))

    def poll():
        if not result["done"]:
            el = int(time.monotonic() - t0)
            m, s = divmod(el, 60)
            timer_lbl.config(text=f"Packages: {', '.join(missing)} · Elapsed: {m:02d}:{s:02d}")
        try:
            while True:
                kind, val = q.get_nowait()
                if kind == "log":
                    log.insert("end", val)
                    log.see("end")
                elif kind == "done":
                    result["done"] = True
                    pbar.stop()
                    result["ok"] = val
                    if val:
                        title_lbl.config(text="Setup Complete! Launching app...", fg="#10b981")
                        log.insert("end", "\nAll dependencies installed! Launching Media Studio Pro...\n")
                        log.see("end")
                        setup_win.after(700, setup_win.destroy)
                        return
                    else:
                        title_lbl.config(text="Setup Failed — See Error Below", fg="#ef4444")
                        close_btn.config(state="normal", bg="#dc2626")
                        return
        except queue.Empty:
            pass
        setup_win.after(100, poll)

    threading.Thread(target=worker, daemon=True).start()
    poll()
    setup_win.mainloop()
    return result["ok"]