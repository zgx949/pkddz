"""让 T22 夹具可跨 agents/server 复用，兼容 pytest 控制台入口。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
