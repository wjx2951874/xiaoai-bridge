"""在服务器上（走家宽出口）自助完成小米扫码登录：出码 -> 轮询 -> 落 token。"""
import json
import sys

import requests

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
BASE = "https://account.xiaomi.com"


def strip_prefix(text):
    return text.replace("&&&START&&&", "", 1)


def main():
    s = requests.Session()
    s.headers.update({"User-Agent": UA})

    r = s.get(
        BASE + "/longPolling/loginUrl",
        params={"_group": "DEFAULT", "sid": "micoapi", "_json": "true"},
        timeout=25,
    )
    info = json.loads(strip_prefix(r.text))
    if info.get("code") != 0:
        print("[FAIL] 拿票据失败:", r.text[:300], flush=True)
        return 1

    qr_url = info["qr"].replace("_qrsize=0", "_qrsize=240")
    img = s.get(qr_url, timeout=25)
    with open("/opt/xiaoai/qr.png", "wb") as f:
        f.write(img.content)
    print(f"[QR] 已生成 {len(img.content)} 字节，有效期 {info.get('timeout')} 秒", flush=True)
    print(f"[LP] {info['lp']}", flush=True)

    print("[WAIT] 等待扫码...", flush=True)
    lr = s.get(info["lp"], timeout=int(info.get("timeout", 300)) + 10)
    body = strip_prefix(lr.text)
    with open("/opt/xiaoai/qr_result.json", "w") as f:
        f.write(body)
    print("[RESULT]", body[:1500], flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
