"""读取云端对话记录，确认能否拿到用户说的话（ASR 文本）。"""
import asyncio
import json

from miservice import MiAccount, MiNAService


async def main():
    account = MiAccount(None, "", "", token_store="/opt/xiaoai/.mi.token")
    mina = MiNAService(account)
    dev = (await mina.device_list())[0]
    res = await mina.get_latest_ask(dev["deviceID"])
    print(f"记录条数: {len(res) if res else 0}", flush=True)
    for item in (res or [])[-5:]:
        print(json.dumps(
            {k: item.get(k) for k in ("query", "time", "requestId", "domain", "answers")},
            ensure_ascii=False,
        )[:500], flush=True)


if __name__ == "__main__":
    asyncio.run(main())
