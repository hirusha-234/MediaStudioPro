import json
import os
import ssl
import time
import urllib.parse
import urllib.request

from app.config import load_hf_token
from app.utils import SafeHFRedirectHandler, fmt_eta

FALLBACK_REPOS = {
    "tiny": "Systran/faster-whisper-tiny",
    "base": "Systran/faster-whisper-base",
    "small": "Systran/faster-whisper-small",
    "medium": "Systran/faster-whisper-medium",
    "large-v3-turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
    "large-v3": "Systran/faster-whisper-large-v3",
}


def _build_ssl_context() -> ssl.SSLContext:
    try:
        import certifi
        ca = certifi.where()
        if os.path.isfile(ca):
            return ssl.create_default_context(cafile=ca)
    except Exception:
        pass
    return ssl.create_default_context()


def _resolve_repo_id(model_name: str) -> str:
    try:
        from faster_whisper.utils import _MODELS
        if model_name in _MODELS:
            return _MODELS[model_name]
    except Exception:
        pass
    return FALLBACK_REPOS.get(model_name, f"Systran/faster-whisper-{model_name}")


def download_whisper_model_with_progress(model_name: str, target_dir: str, q, is_cancelled) -> bool:
    repo_id = _resolve_repo_id(model_name)
    os.makedirs(target_dir, exist_ok=True)
    q.put(("busy_bar", True))
    q.put(("status", f"Fetching file list for '{model_name}' ({repo_id})..."))

    hf_token = load_hf_token() or None
    ssl_ctx = _build_ssl_context()
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=ssl_ctx),
        SafeHFRedirectHandler(),
    )

    api_url = f"https://huggingface.co/api/models/{repo_id}/tree/main?recursive=1"
    api_headers = {"User-Agent": "MediaStudioPro/1.0", "Accept": "application/json"}
    if hf_token:
        api_headers["Authorization"] = f"Bearer {hf_token}"

    try:
        req = urllib.request.Request(api_url, headers=api_headers)
        with opener.open(req, timeout=30) as resp:
            tree = json.loads(resp.read().decode("utf-8"))
    finally:
        q.put(("busy_bar", False))

    repo_files = [
        {"path": item["path"], "size": int(item["size"])}
        for item in tree
        if item.get("type") == "file"
        and item.get("size") is not None
        and not item.get("path", "").startswith(".git")
    ]
    if not repo_files:
        raise RuntimeError(f"No downloadable files found in {repo_id}")

    total_bytes = max(1, sum(f["size"] for f in repo_files))
    done_bytes = 0
    session_bytes = 0
    last_bytes = 0
    speed_bps = 0.0
    last_speed_t = time.monotonic()
    last_ui_t = 0.0

    for idx, rf in enumerate(repo_files, 1):
        if is_cancelled():
            return False

        rel_path = rf["path"]
        f_size = rf["size"]
        dst_path = os.path.join(target_dir, rel_path.replace("/", os.sep))
        os.makedirs(os.path.dirname(dst_path), exist_ok=True)

        if os.path.isfile(dst_path) and os.path.getsize(dst_path) == f_size:
            done_bytes += f_size
            q.put(("file_prog", min(0.99, done_bytes / total_bytes)))
            continue

        encoded_path = urllib.parse.quote(rel_path, safe="/")
        url = f"https://huggingface.co/{repo_id}/resolve/main/{encoded_path}"
        part_path = dst_path + ".part"
        headers = {"User-Agent": "MediaStudioPro/1.0"}
        if hf_token:
            headers["Authorization"] = f"Bearer {hf_token}"

        q.put(("log", f"  [{idx}/{len(repo_files)}] {rel_path} ({f_size / (1024 * 1024):.1f} MB)"))

        for attempt in range(1, 4):
            file_written = 0
            try:
                req = urllib.request.Request(url, headers=headers)
                with opener.open(req, timeout=60) as resp, open(part_path, "wb") as out_f:
                    while True:
                        if is_cancelled():
                            out_f.close()
                            if os.path.exists(part_path):
                                os.remove(part_path)
                            return False

                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        out_f.write(chunk)
                        n = len(chunk)
                        file_written += n
                        done_bytes += n
                        session_bytes += n

                        now = time.monotonic()
                        dt_speed = now - last_speed_t
                        if dt_speed >= 0.4:
                            inst_bps = (session_bytes - last_bytes) / dt_speed
                            speed_bps = inst_bps if speed_bps == 0 else (0.35 * inst_bps + 0.65 * speed_bps)
                            last_bytes = session_bytes
                            last_speed_t = now

                        if now - last_ui_t >= 0.12:
                            last_ui_t = now
                            pct = min(0.99, done_bytes / total_bytes)
                            mb_d = done_bytes / (1024 * 1024)
                            mb_t = total_bytes / (1024 * 1024)
                            mb_s = speed_bps / (1024 * 1024)
                            eta = fmt_eta((total_bytes - done_bytes) / speed_bps) if speed_bps > 1024 else "--:--"
                            q.put(("file_prog", pct))
                            q.put(("status",
                                   f"Downloading '{model_name}' [{rel_path}] — "
                                   f"{mb_d:.1f}/{mb_t:.1f} MB · {mb_s:.2f} MB/s · ETA {eta}"))
                break
            except Exception as err:
                done_bytes = max(0, done_bytes - file_written)
                if os.path.exists(part_path):
                    try:
                        os.remove(part_path)
                    except OSError:
                        pass
                if attempt == 3 or is_cancelled():
                    raise RuntimeError(f"Failed downloading {rel_path}: {err}") from err
                q.put(("log", f"  Retrying {rel_path} (attempt {attempt + 1}/3)..."))
                time.sleep(1.5)

        os.replace(part_path, dst_path)

    return True