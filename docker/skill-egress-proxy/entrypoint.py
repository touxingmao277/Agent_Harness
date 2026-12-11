"""隔离出网代理容器入口。启动异步代理服务并保持进程前台运行。"""

import asyncio
import sys

sys.path.insert(0, "/app")
from egress_proxy import SkillEgressProxy


asyncio.run(SkillEgressProxy().serve())
