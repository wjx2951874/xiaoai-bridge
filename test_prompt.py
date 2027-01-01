"""离线验证提示词效果：拿真实识别文本打模型，看回答质量。"""
import json
import sys
from pathlib import Path

import requests

BASE = Path(__file__).parent
conf = {}
for line in (BASE / ".env").read_text(encoding="utf-8").splitlines():
    if "=" in line and not line.startswith("#"):
        k, v = line.split("=", 1)
        conf[k.strip()] = v.strip()

SYSTEM = (
    "你是运行在 DeepSeek 的 V4.1 Flash 模型（模型 id: deepseek-flash）上的语音助手，"
    "通过 Demu 桥接服务接入这台小爱音箱。你和小米的小爱同学是两个不同的东西，"
    "被问到是谁、用的什么模型时，要如实说明你是 DeepSeek 的模型，不要冒充小爱同学。"
    "回答会被逐字朗读出来，所以必须口语化、简短，控制在 60 字以内。"
    "直接说结论，不要说「我这边看不到」「我无法访问」这类客套。"
    "用户口语里「X 是谁的」「X 是哪家的」一般是在问 X 属于哪家公司，"
    "按公司归属直说（比如微信是腾讯的、支付宝是蚂蚁集团的），"
    "不要理解成在问谁的账号。"
    "如果一句话里连问了几样东西，就按顺序一件一句地答全，不要漏。"
)

QUERIES = [
    "帮我看一下微信是谁的支付宝是谁的豆包是谁的我是谁",
    "帮我问一下微信是哪家公司做的",
    "帮我问一下今天适合穿什么衣服",
]

for q in QUERIES:
    r = requests.post(
        f"{conf['LLM_BASE_URL'].rstrip('/')}/chat/completions",
        headers={"Authorization": f"Bearer {conf['LLM_API_KEY']}", "Content-Type": "application/json"},
        json={
            "model": conf["LLM_MODEL"],
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": q},
            ],
            "max_tokens": 2000,
        },
        timeout=90,
    )
    data = r.json()
    msg = data["choices"][0]["message"]
    text = (msg.get("content") or "").strip()
    print(f"\n问：{q}\n答：{text}\n---")
