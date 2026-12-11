"""MCP 网关的 ERP 地址、监听地址与 HTTP 连接配置。

网关可作为独立进程运行，因此在读取环境变量前加载项目根目录的 `.env`；
已有进程环境变量优先于文件中的值。
"""
import os
from dotenv import load_dotenv

# MCP 网关独立运行时也需要加载项目配置。
load_dotenv(os.path.join(os.path.dirname(__file__), '..', '..', '.env'))

# ERP 后端地址；默认使用本地测试 ERP
ERP_BASE_URL = os.getenv("ERP_BASE_URL", "http://localhost:8081")

# MCP 网关监听配置。
MCP_HOST = os.getenv("MCP_HOST") or "127.0.0.1"
MCP_PORT = int(os.getenv("MCP_PORT") or "9000")

# HTTP 客户端配置
HTTP_TIMEOUT = int(os.getenv("HTTP_TIMEOUT", "30"))
HTTP_MAX_CONNECTIONS = int(os.getenv("HTTP_MAX_CONNECTIONS", "20"))
