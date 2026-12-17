import json
import logging
import os
import subprocess
import sys

APP_NAME = "MediaStudioPro"
APP_VERSION = "1.0.0"
IS_FROZEN = getattr(sys, "frozen", False)

# In VS Code dev mode: use project folder. When packaged/installed (.exe): use writable AppData!
if IS_FROZEN:
    BASE_DIR = os.path.dirname(sys.executable)
    if os.name == "nt":
        DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), APP_NAME)
    elif sys.platform == "darwin":
        DATA_DIR = os.path.join(os.path.expanduser("~/Library/Application Support"), APP_NAME)
    else:
        DATA_DIR = os.path.join(os.path.expanduser("~/.local/share"), APP_NAME)
else:
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    DATA_DIR = BASE_DIR

MODELS_DIR = os.path.join(DATA_DIR, "models")
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
LOG_PATH = os.path.join(DATA_DIR, "app.log")
BUNDLED_BIN_DIR = os.path.join(BASE_DIR, "bin")

os.makedirs(MODELS_DIR, exist_ok=True)
if os.path.isdir(BUNDLED_BIN_DIR) and BUNDLED_BIN_DIR not in os.environ.get("PATH", ""):
    os.environ["PATH"] = BUNDLED_BIN_DIR + os.pathsep + os.environ.get("PATH", "")

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
REQUIRED_PACKAGES = ["customtkinter", "faster-whisper", "huggingface_hub", "static-ffmpeg", "numpy"]
CUDA_PACKAGES = ["nvidia-cublas-cu12", "nvidia-cudnn-cu12"]

VIDEO_FORMATS = ["mp4", "mkv", "webm", "avi", "gif"]
AUDIO_FORMATS = ["mp3", "wav", "aac", "ogg", "flac"]
IMAGE_FORMATS = ["jpg", "png", "webp"]
ALL_FORMATS = VIDEO_FORMATS + AUDIO_FORMATS + IMAGE_FORMATS

WHISPER_MODELS = [
    ("tiny", "~75 MB · Fastest"),
    ("base", "~145 MB · Fast"),
    ("small", "~465 MB · Best Balance"),
    ("medium", "~1.5 GB · High Accuracy"),
    ("large-v3-turbo", "~1.6 GB · Fast + Very Accurate"),
    ("large-v3", "~3.1 GB · Maximum Accuracy"),
]

HW_CANDIDATES = [
    ("NVIDIA NVENC", "h264_nvenc", "hevc_nvenc"),
    ("AMD AMF", "h264_amf", "hevc_amf"),
    ("Intel QuickSync", "h264_qsv", "hevc_qsv"),
    ("Apple VideoToolbox", "h264_videotoolbox", "hevc_videotoolbox"),
]


def setup_logging():
    logging.basicConfig(
        filename=LOG_PATH,
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )

    def _excepthook(exc_type, exc_val, exc_tb):
        logging.exception("Uncaught exception", exc_info=(exc_type, exc_val, exc_tb))
        sys.__excepthook__(exc_type, exc_val, exc_tb)

    sys.excepthook = _excepthook


def load_hf_token() -> str:
    try:
        if os.path.isfile(CONFIG_PATH):
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                tok = json.load(f).get("hf_token", "").strip()
                if tok:
                    return tok
    except Exception:
        pass
    return os.environ.get("HF_TOKEN", "").strip()


def save_hf_token(token: str):
    data = {}
    if os.path.isfile(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            pass
    data["hf_token"] = token.strip()
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)