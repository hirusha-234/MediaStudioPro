import os
import subprocess
import urllib.parse
import urllib.request

from app.config import MODELS_DIR, NO_WINDOW


class SafeHFRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Keep Bearer token for huggingface.co, strip it on CDN/S3 redirects."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_req:
            host = (urllib.parse.urlparse(newurl).hostname or "").lower()
            if host != "huggingface.co":
                new_req.headers.pop("Authorization", None)
                new_req.unredirected_hdrs.pop("Authorization", None)
        return new_req


def get_duration(path: str) -> float:
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", path],
            capture_output=True, text=True, creationflags=NO_WINDOW, timeout=10
        ).stdout.strip()
        return max(0.0, float(out))
    except Exception:
        return 0.0


def parse_time_to_sec(t: str) -> float | None:
    t = t.strip()
    if not t:
        return None
    try:
        parts = [float(p) for p in t.split(":")]
        if len(parts) == 1:
            return parts[0]
        if len(parts) == 2:
            return parts[0] * 60 + parts[1]
        if len(parts) == 3:
            return parts[0] * 3600 + parts[1] * 60 + parts[2]
    except ValueError:
        pass
    return None


def fmt_srt_time(seconds: float) -> str:
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def fmt_eta(seconds: float) -> str:
    if seconds < 0 or seconds > 359999:
        return "--:--"
    s = int(round(seconds))
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def unique_path(path: str) -> str:
    base, ext = os.path.splitext(path)
    n = 1
    while os.path.exists(path):
        path = f"{base}_{n}{ext}"
        n += 1
    return path


def folder_size_mb(path: str) -> float:
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            fp = os.path.join(root, f)
            if os.path.isfile(fp):
                total += os.path.getsize(fp)
    return total / (1024 * 1024)


def model_local_path(name: str) -> str:
    return os.path.join(MODELS_DIR, name)


def is_model_installed(name: str) -> bool:
    return os.path.isfile(os.path.join(model_local_path(name), "model.bin"))