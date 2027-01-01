"""从云端 userprofile 接口读对话记录（deviceId 必须用音箱自身的 ID）。"""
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
    speaker_id = dev["deviceID"]
    print(f"音箱: {dev.get('name')} / {dev.get('hardware')} / {speaker_id}", flush=True)

    ts = int(time.time() * 1000)
    url = (
        "https://userprofile.mina.mi.com/device_profile/v2/conversation"
        f"?source=dialogu&hardware={dev.get('hardware')}&timestamp={ts}&limit=10"
    )
    cookies = {
        "deviceId": speaker_id,
        "serviceToken": tok["micoapi"][1],
        "userId": str(tok["userId"]),
    }
    r = requests.get(url, cookies=cookies, headers={"User-Agent": UA}, timeout=20)
    body = r.text.replace("&&&START&&&", "", 1)
    print(f"http={r.status_code} len={len(body)}", flush=True)
    try:
        data = json.loads(body)
    except ValueError:
        print("原始:", body[:300], flush=True)
        return
    payload = data.get("data")
    if isinstance(payload, str):
        payload = json.loads(payload)
    records = (payload or {}).get("records") or []
    print(f"记录条数: {len(records)}", flush=True)
    for rec in records[:6]:
        print(
            json.dumps(
                {
                    "query": rec.get("query"),
                    "time": rec.get("time"),
                    "answer": [
                        a.get("tts", {}).get("text") for a in rec.get("answers", [])
                    ][:1],
                },
                ensure_ascii=False,
            )[:300],
            flush=True,
        )


if __name__ == "__main__":
    asyncio.run(main())
