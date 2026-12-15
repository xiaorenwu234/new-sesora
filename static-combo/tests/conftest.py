"""pytest 配置：把 static-combo 根目录加到 sys.path，便于 `from scombo...` 导入。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
