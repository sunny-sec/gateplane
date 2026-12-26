"""
GatePlane 全局运行配置模块 — 集中管理服务端口、数据路径、隐私守卫与安全默认值。
严禁使用 8686 / 8788 / 9222（保留给其他本地工具），默认固定使用 8900 / 8901。
"""

from __future__ import annotations

import os
from pathlib import Path

# 项目根目录与默认运行数据目录（SQLite WAL 与导出缓存落在 data/ 下）
PACKAGE_DIR: Path = Path(__file__).resolve().parent
PROJECT_ROOT: Path = PACKAGE_DIR.parent.parent
DEFAULT_DATA_DIR: Path = Path(os.environ.get("GATEPLANE_DATA_DIR", str(PROJECT_ROOT / "data")))
DEFAULT_DB_PATH: Path = Path(
    os.environ.get("GATEPLANE_DB_PATH", str(DEFAULT_DATA_DIR / "gateplane.sqlite"))
)

# 静态前端产物目录与模板目录
STATIC_DIR: Path = PACKAGE_DIR / "static"
TEMPLATES_DIR: Path = PACKAGE_DIR / "templates"

# 默认监听地址与端口（主服务 8900，独立协议级仿真上游 8901）
MAIN_HOST: str = os.environ.get("GATEPLANE_HOST", "127.0.0.1")
MAIN_PORT: int = int(os.environ.get("GATEPLANE_PORT", "8900"))
SIM_UPSTREAM_HOST: str = os.environ.get("GATEPLANE_SIM_HOST", "127.0.0.1")
SIM_UPSTREAM_PORT: int = int(os.environ.get("GATEPLANE_SIM_PORT", "8901"))
SIM_UPSTREAM_BASE_URL: str = f"http://{SIM_UPSTREAM_HOST}:{SIM_UPSTREAM_PORT}"

# 默认审批挂起窗口（秒）与上游调用超时时间（秒）
DEFAULT_ASK_WAIT_SECONDS: float = float(os.environ.get("GATEPLANE_ASK_WAIT_SECONDS", "25"))
UPSTREAM_HTTP_TIMEOUT_SECONDS: float = float(os.environ.get("GATEPLANE_UPSTREAM_TIMEOUT", "15"))

# 创世区块前置哈希（64 个 0），用于 SHA-256 哈希链审计验签
GENESIS_HASH: str = "0" * 64
