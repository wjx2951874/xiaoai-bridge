"""小爱音箱 ↔ 大模型 桥接服务。

循环逻辑：
  1. 轮询小米云端对话记录，拿用户说的话（ASR 文本）
  2. 以「帮我 / 请 / 问一下」开头 → 认为是要交给大模型处理的
  3. 调 OpenAI 兼容接口拿回答（没配 key 时降级为复述模式）
  4. 用音箱原生 TTS 播报

没有小米账号密码，靠 .mi.token 里的 passToken 换服务令牌，令牌失效会自动重登。
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

import requests

from miservice import MiAccount, MiNAService

BASE = Path("/opt/xiaoai")
STATE = BASE / ".bridge_state.json"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
KEY_WORDS = ("帮我", "请", "问一下", "查一下")
POLL_SECONDS = 0.8


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def load_env() -> dict:
    conf = {}
    env_file = BASE / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            conf[k.strip()] = v.strip().strip('"').strip("'")
    for k in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL"):
        if os.environ.get(k):
            conf[k] = os.environ[k]
    return conf


class Bridge:
    def __init__(self) -> None:
        self.conf = load_env()
        self.account = MiAccount(None, "", "", token_store=str(BASE / ".mi.token"))
        self.mina = MiNAService(self.account)
        self.device = None
        self.cookies = {}
        self.last_time = 0
        self.system_prompt = (
            "你是运行在 DeepSeek 的 V4.1 Flash 模型（模型 id: deepseek-flash）上的语音助手，"
            "通过 Demu 桥接服务接入这台小爱音箱。你和小米的小爱同学是两个不同的东西，"
            "被问到是谁、用的什么模型时，要如实说明你是 DeepSeek 的模型，不要冒充小爱同学。"
            "回答会被逐字朗读出来，所以必须口语化、简短，控制在 60 字以内，"
            "不要用 Markdown、列表、括号说明，也不要念表情符号。"
            "直接说结论，不要说「我这边看不到」「我无法访问」这类客套；"
            "如果对方连着问了好几件事，就一件一件简短回答，别漏。"
            "用户口语里「X 是谁的」「X 是哪家的」一般是在问 X 属于哪家公司，"
            "按公司归属直说（比如微信是腾讯的、支付宝是蚂蚁集团的），"
            "不要理解成在问谁的账号。"
            "如果一句话里连问了几样东西，就按顺序一件一句地答全，不要漏。"
            "语音识别可能有错字，按发音猜它的本意，不要反问对方说了什么。"
        )

    async def setup(self) -> None:
        self.device = (await self.mina.device_list())[0]
        tok = self.account.token
        self.cookies = {
            "deviceId": self.device["deviceID"],
            "serviceToken": tok["micoapi"][1],
            "userId": str(tok["userId"]),
        }
        log(f"音箱: {self.device.get('name')} / {self.device.get('hardware')}")

        if STATE.exists():
            try:
                self.last_time = int(json.loads(STATE.read_text())["last_time"])
            except Exception:
                self.last_time = 0
        if not self.last_time:
            self.last_time = max((int(r.get("time", 0)) for r in self.fetch()), default=0)
            self.save_state()
        log(f"基线时间={self.last_time}，只处理比它新的问句")

        try:
            await self.mina.player_set_volume(self.device["deviceID"], 70)
            log("音量已固定为 70")
        except Exception as exc:
            log(f"[音量设置失败] {exc}")

        mode = "大模型" if self.conf.get("LLM_API_KEY") else "复述"
        log(f"当前模式: {mode}（模型={self.conf.get('LLM_MODEL', '-')}）")

    def save_state(self) -> None:
        STATE.write_text(json.dumps({"last_time": self.last_time}), encoding="utf-8")
        os.chmod(STATE, 0o600)

    def fetch(self) -> list[dict]:
        ts = int(time.time() * 1000)
        url = (
            "https://userprofile.mina.mi.com/device_profile/v2/conversation"
            f"?source=dialogu&hardware={self.device.get('hardware')}&timestamp={ts}&limit=5"
        )
        try:
            r = requests.get(url, cookies=self.cookies, headers={"User-Agent": UA}, timeout=15)
            payload = json.loads(r.text.replace("&&&START&&&", "", 1)).get("data")
            if isinstance(payload, str):
                payload = json.loads(payload)
            return (payload or {}).get("records") or []
        except Exception as exc:  # 网络抖动不该弄死整个服务
            log(f"[轮询异常] {exc}")
            return []

    def ask_llm(self, question: str) -> str:
        key = self.conf.get("LLM_API_KEY")
        if not key:
            return f"你说的是，{question.lstrip('帮我请').strip('，。？')}。模型还没接上，我先复述一遍。"
        base = self.conf.get("LLM_BASE_URL", "https://api.deepseek.com").rstrip("/")
        body = {
            "model": self.conf.get("LLM_MODEL", "deepseek-flash"),
            "messages": [
                {"role": "system", "content": self.system_prompt},
                {"role": "user", "content": question},
            ],
            "max_tokens": 2000,
        }
        try:
            r = requests.post(
                f"{base}/chat/completions",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json=body,
                timeout=60,
            )
            data = r.json()
            if r.status_code != 200:
                log(f"[模型错误] {r.status_code} {json.dumps(data, ensure_ascii=False)[:300]}")
                return "模型这边出了点问题，稍后再试一次。"
            msg = data["choices"][0]["message"]
            text = (msg.get("content") or msg.get("reasoning_content") or "").strip()
            return text or "这次没想出答案。"
        except Exception as exc:
            log(f"[模型异常] {exc}")
            return "连不上模型，等一下再问我。"

    async def speak(self, text: str) -> None:
        """播报，mi 云到设备的通道偶尔会超时，重试几次再放弃。"""
        for attempt in range(1, 4):
            try:
                # 小爱自己有 NLP，常在 2 秒内先答一遍；播报前先把它正在说的掐掉，少一点双声
                try:
                    await self.mina.player_pause(self.device["deviceID"])
                except Exception:
                    pass
                ok = await self.mina.text_to_speech(self.device["deviceID"], text)
                if ok:
                    log(f"[播报] 成功(第{attempt}次) :: {text[:80]}")
                    return
                log(f"[播报] 第{attempt}次返回假值")
            except Exception as exc:
                log(f"[播报] 第{attempt}次失败: {exc}")
            await asyncio.sleep(2)
        log("[播报] 三次都没成功，放弃这条")

    async def run(self) -> None:
        await self.setup()
        while True:
            recs = self.fetch()
            # 接口返回是“最新在前”，反转后按时间从旧到新处理
            for rec in reversed(recs):
                t = int(rec.get("time", 0))
                if t <= self.last_time:
                    continue
                self.last_time = t
                self.save_state()
                q = (rec.get("query") or "").strip()
                if not q:
                    continue
                log(f"[听到] {q}")
                if not any(q.startswith(k) for k in KEY_WORDS):
                    log("[跳过] 不是交办类型的问句，交给小爱自己处理")
                    continue
                # 先掐断小爱可能正在进行的原生回答，再去问模型：
                # 模型要跑 1 秒多，等它返回再掐就晚了半句
                try:
                    await self.mina.player_pause(self.device["deviceID"])
                    log("[抢断] 已暂停小爱的原生播报")
                except Exception as exc:
                    log(f"[抢断失败] {exc}")
                answer = await asyncio.to_thread(self.ask_llm, q)
                log(f"[回答] {answer[:120]}")
                await self.speak(answer)
            await asyncio.sleep(POLL_SECONDS)


if __name__ == "__main__":
    asyncio.run(Bridge().run())
