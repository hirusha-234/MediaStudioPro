import os
import time
import urllib.request

from app.config import load_hf_token
from app.utils import SafeHFRedirectHandler, fmt_eta


def download_whisper_model_with_progress(model_name: str, target_dir: str, q, is_cancelled) -> bool:
    from huggingface_hub import HfApi, hf_hub_url
    from huggingface_hub.hf_api import RepoFile

    try:
        from faster_whisper.utils import _MODELS
        repo_id = _MODELS[model_name]
    except Exception:
        repo_id = f"Systran/faster-whisper-{model_name}"

    os.makedirs(target_dir, exist_ok=True)
    q.put(("busy_bar", True))
    q.put(("status", f"Fetching file list for '{model_name}' ({repo_id})..."))

    hf_token = load_hf_token() or None
    api = HfApi(token=hf_token)
    tree = list(api.list_repo_tree(repo_id, recursive=True))
    repo_files = [f for f in tree if isinstance(f, RepoFile) and f.size is not None]
    q.put(("busy_bar", False))
    if not repo_files:
        raise RuntimeError(f"No downloadable files found in {repo_id}")

    total_bytes = max(1, sum(f.size for f in repo_files))
    done_bytes = 0
    session_bytes = 0
    last_bytes = 0
    speed_bps = 0.0
    last_speed_t = time.monotonic()
    last_ui_t = 0.0
    opener = urllib.request.build_opener(SafeHFRedirectHandler())

    for idx, rf in enumerate(repo_files, 1):
        if is_cancelled():
            return False

        dst_path = os.path.join(target_dir, rf.path.replace("/", os.sep))
        os.makedirs(os.path.dirname(dst_path), exist_ok=True)

        if os.path.isfile(dst_path) and os.path.getsize(dst_path) == rf.size:
            done_bytes += rf.size
            q.put(("file_prog", min(0.99, done_bytes / total_bytes)))
            continue

        url = hf_hub_url(repo_id=repo_id, filename=rf.path)
        part_path = dst_path + ".part"
        headers = {"User-Agent": "MediaStudioPro/1.0"}
        if hf_token:
            headers["Authorization"] = f"Bearer {hf_token}"
        req = urllib.request.Request(url, headers=headers)
        q.put(("log", f"  [{idx}/{len(repo_files)}] {rf.path} ({rf.size / (1024 * 1024):.1f} MB)"))

        with opener.open(req, timeout=30) as resp, open(part_path, "wb") as out_f:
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
                           f"Downloading '{model_name}' [{rf.path}] — "
                           f"{mb_d:.1f}/{mb_t:.1f} MB · {mb_s:.2f} MB/s · ETA {eta}"))

        os.replace(part_path, dst_path)

    return True