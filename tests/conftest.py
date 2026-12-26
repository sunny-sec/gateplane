"""
Pytest 共享夹具 — 为每个测试模块启动临时 SQLite 库与独立临时端口仿真上游 HTTP 服务，
确保 100% 真实走 HTTP 协议且零污染真实数据与固定端口。
"""

from __future__ import annotations

import socket
import threading
import time
from pathlib import Path
from typing import Iterator

import httpx
import pytest
import uvicorn

from gateplane.app import create_app
from gateplane.sim_upstream import create_sim_upstream_app


def _find_free_port() -> int:
    """申请一个当前未被占用的本地回环临时端口"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="session")
def sim_upstream_url() -> Iterator[str]:
    """会话级拉起独立协议级仿真上游 HTTP 服务"""
    port = _find_free_port()
    app = create_sim_upstream_app()
    cfg = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(cfg)
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(40):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    t.join(timeout=2.0)


@pytest.fixture()
def app_client(tmp_path: Path, sim_upstream_url: str) -> Iterator[httpx.AsyncClient]:
    """构造挂载临时 SQLite 并指向临时仿真上游的异步测试客户端（实际使用 ASGITransport 直连主应用）"""
    # 每次测试重置仿真上游内存态（绕过系统代理直连回环地址）
    with httpx.Client(trust_env=False) as sync_c:
        sync_c.post(f"{sim_upstream_url}/internal/reset/ws-medical", timeout=3.0)
        sync_c.post(f"{sim_upstream_url}/internal/reset/ws-manufacturing", timeout=3.0)

    db_file = tmp_path / "gateplane_test.sqlite"
    app = create_app(db_path=db_file, with_sim=False)
    # 将两个工作空间的上游 URL 重定向至临时仿真端口
    for ws_id in ("ws-medical", "ws-manufacturing"):
        app.state.db.execute(
            """
            UPDATE workspaces
            SET dify_base_url = ?, ragflow_base_url = ?, mcp_http_url = ?
            WHERE workspace_id = ?
            """,
            (
                f"{sim_upstream_url}/dify",
                f"{sim_upstream_url}/ragflow",
                f"{sim_upstream_url}/mcp",
                ws_id,
            ),
        )

    transport = httpx.ASGITransport(app=app)
    client = httpx.AsyncClient(transport=transport, base_url="http://testserver")
    client._gp_app = app  # type: ignore[attr-defined]
    yield client
    # 异步关闭由测试用例所在事件循环处理或显式关闭数据库句柄
    app.state.db.close()
