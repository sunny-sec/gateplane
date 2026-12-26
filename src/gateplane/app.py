"""
GatePlane 主服务装配模块 — 集成控制面/数据面路由、SQLite WAL 初始化、
双行业标杆种子载入、可选后台拉起独立 8901 仿真上游线程，以及静态 React 控制台托管。
"""

from __future__ import annotations

import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from gateplane.api.routes_control import router as control_router
from gateplane.api.routes_proxy import router as proxy_router
from gateplane.config import (
    DEFAULT_DB_PATH,
    SIM_UPSTREAM_HOST,
    SIM_UPSTREAM_PORT,
    STATIC_DIR,
)
from gateplane.db import GatePlaneDB
from gateplane.engines.runtime_oversight import ApprovalWaitHub
from gateplane.seed import seed_all_workspaces
from gateplane.sim_upstream import create_sim_upstream_app


class _SimServerThread:
    """在独立守护线程中运行 8901 协议级仿真上游 HTTP 服务，实现单命令真双进程通信体验"""

    def __init__(self, host: str = SIM_UPSTREAM_HOST, port: int = SIM_UPSTREAM_PORT) -> None:
        self.host = host
        self.port = port
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        app = create_sim_upstream_app()
        cfg = uvicorn.Config(app, host=self.host, port=self.port, log_level="warning")
        self._server = uvicorn.Server(cfg)
        self._thread = threading.Thread(target=self._server.run, name="gateplane-sim-upstream", daemon=True)
        self._thread.start()
        # 短暂等待端口监听就绪，避免首批请求遭遇连接拒绝
        for _ in range(30):
            if self._server.started:
                break
            time.sleep(0.05)

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)


def create_app(
    *,
    db_path: Path | str | None = None,
    with_sim: bool = False,
) -> FastAPI:
    """构建并配置 GatePlane 主 FastAPI 应用"""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        sim_runner: _SimServerThread | None = None
        if with_sim:
            sim_runner = _SimServerThread()
            sim_runner.start()
            # 启动时将 SQLite 中所有工作空间（含自定义上传文档）的 ACTIVE 文档同步回仿真上游内存态
            try:
                import httpx
                from gateplane.config import SIM_UPSTREAM_BASE_URL

                with httpx.Client(trust_env=False) as client:
                    for ws in app.state.db.list_workspaces():
                        if ws.get("upstream_mode") != "sim":
                            continue
                        ws_id = ws["workspace_id"]
                        active_docs = app.state.db.list_documents(ws_id, status="ACTIVE")
                        if ws_id not in ("ws-medical", "ws-manufacturing"):
                            client.post(f"{SIM_UPSTREAM_BASE_URL}/internal/init-workspace/{ws_id}", timeout=3.0)
                        for doc in active_docs:
                            client.post(
                                f"{SIM_UPSTREAM_BASE_URL}/dify/v1/datasets/{ws_id}/documents",
                                json=doc,
                                timeout=3.0,
                            )
            except Exception:
                pass
        try:
            yield
        finally:
            if sim_runner is not None:
                sim_runner.stop()
            app.state.db.close()

    app = FastAPI(
        title="GatePlane Control Plane & Sidecar Gateway",
        description="面向企业私有化 Dify / RAGFlow 的零侵入知识发版与运行时治理控制面",
        version="0.1.0",
        lifespan=lifespan,
    )

    # 本地开发阶段允许 Vite dev server 跨域访问
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    db = GatePlaneDB(db_path=db_path or DEFAULT_DB_PATH)
    seed_all_workspaces(db)
    app.state.db = db
    app.state.wait_hub = ApprovalWaitHub()

    app.include_router(control_router)
    app.include_router(proxy_router)

    # 挂载编译后的 React 企业控制台静态资源
    assets_dir = STATIC_DIR / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/", include_in_schema=False, response_model=None)
    async def serve_root() -> FileResponse | JSONResponse:
        index_file = STATIC_DIR / "index.html"
        if index_file.exists():
            return FileResponse(str(index_file))
        return JSONResponse(
            {
                "service": "gateplane",
                "message": "前端控制台尚未构建，请运行 web 构建后刷新，或访问 /docs 查看 API 文档。",
            }
        )

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str):
        # 避免吞掉 API 与文档路由
        if full_path.startswith(("api/", "v1/", "docs", "openapi.json", "redoc")):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        candidate = STATIC_DIR / full_path
        if candidate.is_file():
            return FileResponse(str(candidate))
        index_file = STATIC_DIR / "index.html"
        if index_file.exists():
            return FileResponse(str(index_file))
        return JSONResponse({"detail": "Not Found"}, status_code=404)

    return app
