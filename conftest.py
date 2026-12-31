"""pytest 根配置：注入 packages 与 packages/core 到 sys.path。

CI/macOS 环境用 PYTHONPATH=packages/core 提供裸模块导入（ingestion、trade_date 等）；
Windows PowerShell 下 PYTHONPATH 对 venv 解释器不生效，统一在 conftest 注入，
使 `python -m pytest tests/ -q --cov=packages --cov=services` 在任何裸环境可跑。
"""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
for _p in (_ROOT / "packages", _ROOT / "packages" / "core"):
    _s = str(_p)
    if _s not in sys.path:
        sys.path.insert(0, _s)
