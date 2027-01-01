"""用扫码拿到的 passToken 换取服务令牌，并列出小爱设备。"""
import asyncio
import json
import secrets
import string
from pathlib import Path

from miservice import MiAccount, MiNAService

BASE = Path("/opt/xiaoai")


def new_device_id():
    alphabet = string.ascii_uppercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(16))


async def main():
    res = json.loads((BASE / "qr_result.json").read_text(encoding="utf-8"))
    user_id = str(res["userId"])
    pass_token = res["passToken"]

    account = MiAccount(None, "", "", token_store=str(BASE / ".mi.token"))
    account.token = {
        "deviceId": new_device_id(),
        "userId": user_id,
        "passToken": pass_token,
    }
    await account.login("micoapi")
    print("[OK] 服务令牌已签发，写入 /opt/xiaoai/.mi.token", flush=True)

    mina = MiNAService(account)
    devices = await mina.device_list()
    print(f"[OK] 设备数 {len(devices)}", flush=True)
    for d in devices:
        print(
            f"  name={d.get('name')} hardware={d.get('hardware')} "
            f"deviceId={d.get('deviceID')} miotDID={d.get('miotDID')}",
            flush=True,
        )


if __name__ == "__main__":
    asyncio.run(main())
