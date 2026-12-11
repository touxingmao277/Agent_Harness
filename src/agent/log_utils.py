"""集中配置结构化日志。

各模块复用预定义的日志器。格式化时压平多行并遮盖常见凭据、URL 和路径，
降低日志泄露敏感配置或原始异常堆栈的风险。
"""
import logging
import json
import re
import sys
from datetime import datetime


class JSONFormatter(logging.Formatter):
    """JSON 格式日志"""

    def format(self, record):
        # 只保留单行有限长度的消息，并在序列化前遮盖敏感信息。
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


# 预定义五个模块日志器，调用方按职责选择。
agent_logger = get_logger("agent")        # Agent 核心逻辑
mcp_logger = get_logger("mcp")            # MCP 工具相关
sandbox_logger = get_logger("sandbox")    # 沙箱操作
web_logger = get_logger("web")            # Web API 层
middleware_logger = get_logger("middleware")  # 中间件
