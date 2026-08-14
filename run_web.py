"""Unified Web Server launcher for Cross-Border E-commerce Multi-Agent ERP Platform."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import uvicorn  # noqa: E402


def main() -> None:
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))
    print(f"\n=== 跨境电商多智能体 ERP 平台启动中 ===")
    print(f"浅色调 Web 控制塔：http://{host}:{port}")
    print(f"OpenAPI / Swagger：http://{host}:{port}/docs\n")
    uvicorn.run("ecom_agent.api.app:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
