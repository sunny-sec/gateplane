"""
GatePlane 命令行启动入口 — 支持单命令同时拉起 8900 控制面主服务与 8901 独立仿真上游。
"""

from __future__ import annotations

import argparse

import uvicorn

from gateplane.app import create_app
from gateplane.config import MAIN_HOST, MAIN_PORT, SIM_UPSTREAM_HOST, SIM_UPSTREAM_PORT
from gateplane.sim_upstream import create_sim_upstream_app


def main() -> None:
    """解析命令行参数并启动 GatePlane 服务"""
    parser = argparse.ArgumentParser(description="GatePlane 企业级 AI 知识发版与旁路治理控制面")
    parser.add_argument("--host", default=MAIN_HOST, help="主服务监听地址（默认 127.0.0.1）")
    parser.add_argument("--port", type=int, default=MAIN_PORT, help="主服务监听端口（默认 8900）")
    parser.add_argument("--with-sim", action="store_true", help="同时拉起 8901 协议级仿真上游服务")
    parser.add_argument("--sim-only", action="store_true", help="仅单独启动 8901 仿真上游服务")
    args = parser.parse_args()

    if args.sim_only:
        sim_app = create_sim_upstream_app()
        uvicorn.run(sim_app, host=SIM_UPSTREAM_HOST, port=SIM_UPSTREAM_PORT, log_level="info")
        return

    app = create_app(with_sim=args.with_sim)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
