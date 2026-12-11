"""受控搜索 Skill 的固定测试脚本，只用于运行时夹具验证。"""

import json
import urllib.request


with open("/run/input.json", "r", encoding="utf-8") as input_file:
    request = json.load(input_file)

query = request["query"]
if not isinstance(query, str) or not query.strip():
    raise ValueError("query must be a non-empty string")

with urllib.request.urlopen("https://example.com/", timeout=10) as response:
    if response.status != 200:
        raise RuntimeError("unexpected fixture response")
    response.read(4096)

print(
    json.dumps(
        {
            "results": [
                {
                    "title": "Example Domain",
                    "url": "https://example.com/",
                    "snippet": "Verified fixture source for " + query.strip(),
                }
            ],
            "warnings": [],
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
)
