"""持续轮询云端对话记录，捕获新出现的问句（验证实时性与 ASR 文本）。"""
import asyncio
import json
import time
from pathlib import Path

import requests

from miservice import MiAccount, MiNAService

BASE = Path("/opt/xiaoai")
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


async def main():
    account = MiAccount(None, "", "", token_store=str(BASE / ".mi.token"))
    mina = MiNAService(account)
    dev = (await mina.device_list())[0]
    tok = account.token
    cookies = {
        "deviceId": dev["deviceID"],
        "serviceToken": tok["micoapi"][1],
        "userId": str(tok["userId"]),
    }
    hardware = dev.get("hardware")

    def fetch():
        ts = int(time.time() * 1000)
        url = (
            "https://userprofile.mina.mi.com/device_profile/v2/conversation"
            f"?source=dialogu&hardware={hardware}&timestamp={ts}&limit=5"
        )
        r = requests.get(url, cookies=cookies, headers={"User-Agent": UA}, timeout=15)
        payload = json.loads(r.text.replace("&&&START&&&", "", 1)).get("data")
        if isinstance(payload, str):
            payload = json.loads(payload)
        return (payload or {}).get("records") or []

    first = fetch()
    newest = max((int(x.get("time", 0)) for x in first), default=0)
    print(f"[基线] 已知最新记录时间: {newest}", flush=True)
    deadline = time.time() + 40
    hits = 0
    while time.time() < deadline:
        await asyncio.sleep(1.5)
        for rec in fetch():
            t = int(rec.get("time", 0))
            if t > newest:
                newest = t
                hits += 1
                print(
                    json.dumps(
                        {
                            "query": rec.get("query"),
                            "time": t,
                            "answer": [a.get("tts", {}).get("text") for a in rec.get("answers", [])][:1],
                        },
                        ensure_ascii=False,
                    ),
                    flush=True,
                )
    print(f"[结束] 40 秒内捕获新记录 {hits} 条", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
