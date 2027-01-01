"""小米账号登录：把短信验证码从文件喂进去，避免需要交互终端。"""
import asyncio
import os
from pathlib import Path

from miservice import MiAccount, MiNAService

OTP_FILE = Path("/tmp/xiaoai_otp.txt")


def load_env(path=".env"):
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


async def otp_callback(method):
    if OTP_FILE.exists():
        OTP_FILE.unlink()
    print(f"[OTP] 已触发 {method} 验证码，等待 /tmp/xiaoai_otp.txt ...", flush=True)
    for _ in range(900):
        if OTP_FILE.exists():
            code = OTP_FILE.read_text(encoding="utf-8").strip()
            if code:
                OTP_FILE.unlink()
                print(f"[OTP] 收到验证码，开始校验", flush=True)
                return code
        await asyncio.sleep(1)
    raise Exception("等待验证码超时")


async def main():
    load_env()
    account = MiAccount(
        None,
        os.environ["MI_USER"],
        os.environ["MI_PASS"],
        token_store=".mi.token",
        otp_callback=otp_callback,
    )
    await account.login("micoapi")
    print("[OK] 小米账号登录成功，token 已存入 .mi.token", flush=True)

    mina = MiNAService(account)
    devices = await mina.device_list()
    print(f"[OK] 拉到 {len(devices)} 台小爱设备：", flush=True)
    for d in devices:
        print(
            f"  name={d.get('name')} hardware={d.get('hardware')} "
            f"deviceId={d.get('deviceID')} miotDID={d.get('miotDID')}",
            flush=True,
        )


if __name__ == "__main__":
    asyncio.run(main())
