"""探测 key 属于哪个平台：分别打 DeepSeek 和智谱的 OpenAI 兼容端点。"""
import sys

import requests

KEY = sys.argv[1]
CANDIDATES = [
    ("deepseek", "https://api.deepseek.com", "deepseek-flash"),
    ("zhipu", "https://open.bigmodel.cn/api/paas/v4", "glm-4.7-flash"),
]

for name, base, model in CANDIDATES:
    try:
        r = requests.post(
            f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"},
            json={
                "model": model,
                "messages": [{"role": "user", "content": "只回两个字：收到"}],
                "max_tokens": 60,
            },
            timeout=45,
        )
        body = r.text[:260].replace("\n", " ")
        print(f"[{name}] http={r.status_code} {body}")
    except Exception as exc:
        print(f"[{name}] 异常 {type(exc).__name__}: {exc}")
