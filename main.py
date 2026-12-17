from app.bootstrap import ensure_dependencies_ui
import sys

if not ensure_dependencies_ui():
    sys.exit(1)

from app.config import setup_logging
from app.ui_main import MediaStudioApp

if __name__ == "__main__":
    setup_logging()
    MediaStudioApp().mainloop()