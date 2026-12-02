"""
日志工具模块
结构化日志配置，按模块分 logger
"""
import logging
import json
import re
import sys
from datetime import datetime


class JSONFormatter(logging.Formatter):
    """JSON 格式日志"""

    def format(self, record):
        message = record.getMessage()
        if "Traceback (most recent call last):" in message:
            message = message.split("Traceback (most recent call last):", 1)[0].rstrip()
        message = " ".join(message.splitlines())[:2_000]
        message = re.sub(r'(?i)\b(?:authorization|cookie|set-cookie)\s*[:=]\s*[^\r\n]+', '[REDACTED]', message)
        message = re.sub(r'(?i)\b(?:https?|mongodb(?:\+srv)?)://[^\s]+', '[URL]', message)
        message = re.sub(r'(?i)\b(?:token|api[_-]?key|password|secret)\s*[:=]\s*[^\s,;]+', '[REDACTED]', message)
        message = re.sub(r'(?i)\b[a-z]:[\\/][^\s]+', '[PATH]', message)
        log_entry = {
            "timestamp": datetime.now().isoformat(),
            "level": record.levelname,
            "module": record.name,
            "message": message,
        }
        return json.dumps(log_entry, ensure_ascii=False)


def get_logger(name: str) -> logging.Logger:
    """获取模块 logger"""
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JSONFormatter())
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger


# 预定义模块 logger 预定义 5 个模块 logger，各模块按需导入使用
agent_logger = get_logger("agent")        # Agent 核心逻辑
mcp_logger = get_logger("mcp")            # MCP 工具相关
sandbox_logger = get_logger("sandbox")    # 沙箱操作
web_logger = get_logger("web")            # Web API 层
middleware_logger = get_logger("middleware")  # 中间件
