"""小爱音箱 ↔ 大模型 桥接服务。

循环逻辑：
  1. 轮询小米云端对话记录，拿用户说的话（ASR 文本）
  2. 以「帮我 / 请 / 问一下」开头 → 认为是要交给大模型处理的
  3. 先掐断小爱可能正在进行的原生回答，再调 OpenAI 兼容接口
  4. 回答按标点切句，一句一句连续 TTS，避免长文本被截断、也更像人在说
  5. 保留最近几轮对话，能接着聊
"""
from __future__ import annotations

import asyncio
import json
import os
import re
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
MAX_HISTORY_TURNS = 4  # 保留最近 4 轮，太多会拖慢首字响应
SENTENCE_GAP = 0.35  # 句间停顿，按前一句长度动态调整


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


def split_sentences(text: str) -> list[str]:
    """按中英文标点切句，丢掉纯符号碎片。"""
    parts = re.split(r"(?<=[。！？；!?;\n])", text)
    return [p.strip() for p in parts if p.strip() and len(p.strip()) > 0]


class Bridge:
    def __init__(self) -> None:
        self.conf = load_env()
        self.account = MiAccount(None, "", "", token_store=str(BASE / ".mi.token"))
        self.mina = MiNAService(self.account)
        self.device = None
        self.cookies = {}
        self.last_time = 0
        self.history: list[dict] = []
        self.system_prompt = (
            "你是接在这台小爱音箱上的语音助手，底层是 DeepSeek 的 V4.1 Flash 模型"
            "（模型 id: deepseek-flash），通过 Demu 桥接服务接入。"
            "你和小米的小爱同学是两个不同的东西，被问到是谁、用的什么模型时如实说明，不要冒充小爱。"
            "说话要像家里那种靠谱的熟人：自然、有温度、不端着。"
            "回答会被逐字念出来，所以别提 Markdown、列表、括号、表情符号、网址。"
            "长度按问题来，能一句话说清就一句话，需要展开就两三句，别超过一百字。"
            "直接说结论，不要讲「我这边看不到」「我无法访问」这类客套；"
            "确实办不到就直说办不到，并给个替代办法。"
            "用户口语里「X 是谁的」「X 是哪家的」一般是在问 X 属于哪家公司，"
            "按归属直说（比如微信是腾讯的、支付宝是蚂蚁集团的），不要理解成在问谁的账号。"
            "一句话里连问了几样东西，就按顺序一件一句地答全，不要漏。"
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
        messages = [{"role": "system", "content": self.system_prompt}]
        messages.extend(self.history)
        messages.append({"role": "user", "content": question})

        try:
            r = requests.post(
                f"{base}/chat/completions",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={
                    "model": self.conf.get("LLM_MODEL", "deepseek-flash"),
                    "messages": messages,
                    "max_tokens": 2000,
                },
                timeout=90,
            )
            data = r.json()
            if r.status_code != 200:
                log(f"[模型错误] {r.status_code} {json.dumps(data, ensure_ascii=False)[:300]}")
                return "模型这边出了点问题，稍后再问我一次。"
            msg = data["choices"][0]["message"]
            text = (msg.get("content") or msg.get("reasoning_content") or "").strip()
            if not text:
                return "这次没想出答案。"
            # 记入上下文，下一句能接着聊
            self.history.append({"role": "user", "content": question})
            self.history.append({"role": "assistant", "content": text})
            self.history = self.history[-MAX_HISTORY_TURNS * 2:]
            return text
        except Exception as exc:
            log(f"[模型异常] {exc}")
            return "连不上模型，等一下再问我。"

    async def interrupt(self) -> None:
        """强制停掉音箱当前播放。小爱可能正在抢答，pause 只是暂停，stop 更彻底。"""
        try:
            ok = await self.mina.player_stop(self.device["deviceID"])
            log(f"[抢断] player_stop={ok}")
            return
        except Exception as exc:
            log(f"[抢断] stop 失败: {exc}")
        try:
            await self.mina.player_pause(self.device["deviceID"])
            log("[抢断] 退回 player_pause")
        except Exception as exc:
            log(f"[抢断] pause 也失败: {exc}")

    async def _tts_once(self, text: str) -> bool:
        for attempt in range(1, 4):
            try:
                ok = await self.mina.text_to_speech(self.device["deviceID"], text)
                if ok:
                    return True
                log(f"[播报] 第{attempt}次返回假值")
            except Exception as exc:
                log(f"[播报] 第{attempt}次失败: {exc}")
            await asyncio.sleep(2)
        return False

    async def speak(self, text: str) -> None:
        """逐句播报：长文本一次性下发容易被截断，也会显得像机器念稿。"""
        sentences = split_sentences(text) or [text]
        log(f"[播报] 共 {len(sentences)} 句")
        for idx, sent in enumerate(sentences):
            if idx == 0:
                await self.interrupt()  # 抢在开口之前清一次，别让残留的播放挡住
                await asyncio.sleep(0.2)
            ok = await self._tts_once(sent)
            if not ok:
                log(f"[播报] 放弃第 {idx + 1} 句")
                return
            # 等这句话念完再念下一句：按每秒约 4.5 个字估算
            pause = len(sent) / 4.5 + SENTENCE_GAP
            await asyncio.sleep(pause)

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
                await self.interrupt()
                answer = await asyncio.to_thread(self.ask_llm, q)
                log(f"[回答] {answer}")
                await self.speak(answer)
            await asyncio.sleep(POLL_SECONDS)


if __name__ == "__main__":
    asyncio.run(Bridge().run())
