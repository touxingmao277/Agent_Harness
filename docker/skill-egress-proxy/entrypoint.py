import asyncio
import sys

sys.path.insert(0, "/app")
from egress_proxy import SkillEgressProxy


asyncio.run(SkillEgressProxy().serve())
