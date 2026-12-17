import ctypes
import os
import site
import subprocess
import sys

from app.config import HW_CANDIDATES, NO_WINDOW


def register_cuda_dll_paths():
    """Register pip-installed nvidia/*/bin folders so CTranslate2 finds CUDA 12 DLLs on Windows."""
    if os.name != "nt":
        return
    roots = list(site.getsitepackages())
    try:
        roots.append(site.getusersitepackages())
    except Exception:
        pass
    roots.append(os.path.join(os.path.dirname(os.path.dirname(sys.executable)), "Lib", "site-packages"))

    candidates = []
    for root in roots:
        nv_root = os.path.join(root, "nvidia")
        if os.path.isdir(nv_root):
            for sub in os.listdir(nv_root):
                b = os.path.join(nv_root, sub, "bin")
                if os.path.isdir(b) and b not in candidates:
                    candidates.append(b)

    path_parts = os.environ.get("PATH", "").split(os.pathsep)
    for d in candidates:
        if hasattr(os, "add_dll_directory"):
            try:
                os.add_dll_directory(d)
            except OSError:
                pass
        if d not in path_parts:
            path_parts.insert(0, d)
    os.environ["PATH"] = os.pathsep.join(path_parts)


def has_working_cuda12() -> bool:
    register_cuda_dll_paths()
    try:
        import ctranslate2
        if ctranslate2.get_cuda_device_count() <= 0:
            return False
        if os.name == "nt":
            ctypes.WinDLL("cublas64_12.dll")
            for cudnn_dll in ("cudnn64_9.dll", "cudnn_ops64_9.dll"):
                try:
                    ctypes.WinDLL(cudnn_dll)
                    return True
                except OSError:
                    continue
            return False
        return True
    except Exception:
        return False


def detect_gpu_encoders() -> list[tuple[str, str, str]]:
    available = []
    for label, h264_enc, hevc_enc in HW_CANDIDATES:
        try:
            r = subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi",
                 "-i", "color=c=black:s=256x256:d=0.1",
                 "-pix_fmt", "yuv420p", "-c:v", h264_enc, "-f", "null", "-"],
                capture_output=True, creationflags=NO_WINDOW, timeout=6
            )
            if r.returncode == 0:
                r2 = subprocess.run(
                    ["ffmpeg", "-v", "error", "-f", "lavfi",
                     "-i", "color=c=black:s=256x256:d=0.1",
                     "-pix_fmt", "yuv420p", "-c:v", hevc_enc, "-f", "null", "-"],
                    capture_output=True, creationflags=NO_WINDOW, timeout=6
                )
                available.append((label, h264_enc, hevc_enc if r2.returncode == 0 else ""))
        except Exception:
            pass
    return available


def quality_to_crf(quality_pct: int) -> int:
    return max(14, min(38, round(38 - (quality_pct / 100.0) * 24)))


def build_video_codec_args(codec_choice: str, fmt: str, quality_pct: int,
                           hw_info: tuple[str, str, str] | None) -> list[str]:
    crf = quality_to_crf(quality_pct)
    if fmt == "webm":
        vp9_crf = max(16, min(48, round(50 - (quality_pct / 100.0) * 32)))
        return ["-c:v", "libvpx-vp9", "-crf", str(vp9_crf), "-b:v", "0", "-row-mt", "1"]
    if fmt == "avi":
        q = max(2, min(18, round(20 - (quality_pct / 100.0) * 18)))
        return ["-c:v", "mpeg4", "-q:v", str(q)]

    use_hevc = (codec_choice == "H.265 / HEVC")
    if hw_info:
        _, h264_enc, hevc_enc = hw_info
        enc = hevc_enc if (use_hevc and hevc_enc) else h264_enc
        if "nvenc" in enc:
            return ["-c:v", enc, "-preset", "p4", "-rc", "vbr", "-cq", str(crf), "-b:v", "0"]
        if "qsv" in enc:
            return ["-c:v", enc, "-global_quality", str(crf)]
        if "amf" in enc:
            return ["-c:v", enc, "-rc", "cqp", "-qp_i", str(crf), "-qp_p", str(crf)]
        if "videotoolbox" in enc:
            return ["-c:v", enc, "-q:v", str(max(20, quality_pct))]

    if use_hevc:
        return ["-c:v", "libx265", "-preset", "medium", "-crf", str(crf + 3)]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf)]