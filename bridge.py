"""小爱音箱 ↔ 大模型 桥接服务。

循环逻辑：
  1. 轮询小米云端对话记录，拿用户说的话（ASR 文本）
  2. 以「帮我 / 请 / 问一下 / 查一下」开头 → 认为是要交给大模型处理的
  3. 立刻抢占播放通道（小爱自己的 NLP 常抢先作答）
  4. 流式调用大模型：它吐出第一句我们就念第一句，不等全文
  5. 关掉模型的思考模式，把首字延迟压到一秒以内
  6. 保留最近几轮对话，能接着聊
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import threading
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
SENTENCE_GAP = 0.3  # 句间停顿，按前一句长度动态调整
MIN_SENTENCE_LEN = 6  # 太短的片段不单独念，攒够再播
SENTENCE_END = re.compile(r"[。！？；!?;\n]")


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
    return [p.strip() for p in parts if p.strip()]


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
        log(f"当前模式: {mode}（模型={self.conf.get('LLM_MODEL', '-')}，流式）")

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

    def _stream_producer(self, question: str, queue: asyncio.Queue, loop, err: list[str]) -> None:
        """在线程里读 SSE，攒够一句就丢进队列，让播报不必等全文。"""
        key = self.conf.get("LLM_API_KEY")
        base = self.conf.get("LLM_BASE_URL", "https://api.deepseek.com").rstrip("/")
        messages = [{"role": "system", "content": self.system_prompt}]
        messages.extend(self.history)
        messages.append({"role": "user", "content": question})

        buffer = ""
        try:
            with requests.post(
                f"{base}/chat/completions",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={
                    "model": self.conf.get("LLM_MODEL", "deepseek-flash"),
                    "messages": messages,
                    "max_tokens": 2000,
                    "stream": True,
                    "thinking": {"type": "disabled"},  # 先想后答会白等一秒，语音场景不要
                },
                stream=True,
                timeout=90,
            ) as resp:
                if resp.status_code != 200:
                    err.append(f"http {resp.status_code}: {resp.text[:200]}")
                    return
                for raw in resp.iter_lines(decode_unicode=True):
                    if not raw or not raw.startswith("data:"):
                        continue
                    data = raw[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except ValueError:
                        continue
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    piece = (choices[0].get("delta") or {}).get("content") or ""
                    if not piece:
                        continue
                    buffer += piece
                    while True:
                        m = SENTENCE_END.search(buffer)
                        if not m:
                            break
                        cut = m.end()
                        sent = buffer[:cut].strip()
                        # 太短（“嗯。”之类）就先攒着，免得念得支离破碎
                        if len(sent) < MIN_SENTENCE_LEN and buffer[cut:].strip():
                            break
                        buffer = buffer[cut:]
                        if sent:
                            asyncio.run_coroutine_threadsafe(queue.put(sent), loop)
            if buffer.strip():
                asyncio.run_coroutine_threadsafe(queue.put(buffer.strip()), loop)
        except Exception as exc:
            err.append(f"{type(exc).__name__}: {exc}")
        finally:
            asyncio.run_coroutine_threadsafe(queue.put(None), loop)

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
        for attempt in range(1, 3):
            try:
                ok = await self.mina.text_to_speech(self.device["deviceID"], text)
                if ok:
                    return True
                log(f"[播报] 第{attempt}次返回假值")
            except Exception as exc:
                log(f"[播报] 第{attempt}次失败: {exc}")
            await asyncio.sleep(1.5)
        return False

    async def speak(self, text: str) -> None:
        """逐句播报，用于兜底话术。"""
        for idx, sent in enumerate(split_sentences(text) or [text]):
            if idx == 0:
                await self.interrupt()
                await asyncio.sleep(0.15)
            if not await self._tts_once(sent):
                return
            await asyncio.sleep(len(sent) / 4.5 + SENTENCE_GAP)

    async def answer(self, question: str) -> None:
        """流式应答：边生成边念，第一句到手就开始播。"""
        key = self.conf.get("LLM_API_KEY")
        if not key:
            await self.speak(f"你说的是，{question.lstrip('帮我请').strip('，。？')}。模型还没接上，我先复述一遍。")
            return

        queue: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_running_loop()
        err: list[str] = []
        threading.Thread(
            target=self._stream_producer,
            args=(question, queue, loop, err),
            daemon=True,
        ).start()

        parts: list[str] = []
        started = False
        first_word_at = 0.0
        while True:
            sent = await queue.get()
            if sent is None:
                break
            parts.append(sent)
            if not started:
                await self.interrupt()
                await asyncio.sleep(0.15)
                started = True
                first_word_at = time.time()
            if not await self._tts_once(sent):
                log("[播报] 中途失败，停止本条")
                break
            await asyncio.sleep(len(sent) / 4.5 + SENTENCE_GAP)

        answer = "".join(parts).strip()
        if not answer:
            reason = err[0] if err else "空回答"
            log(f"[模型失败] {reason}")
            await self.speak("模型这边没应上来，稍后再问我一次。")
            return
        log(f"[回答] {answer}")
        self.history.append({"role": "user", "content": question})
        self.history.append({"role": "assistant", "content": answer})
        self.history = self.history[-MAX_HISTORY_TURNS * 2:]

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
                # 先掐断小爱可能正在进行的原生回答，再去问模型
                await self.interrupt()
                t0 = time.time()
                await self.answer(q)
                log(f"[耗时] 从识别到播报结束 {time.time() - t0:.1f}s")
            await asyncio.sleep(POLL_SECONDS)


if __name__ == "__main__":
    asyncio.run(Bridge().run())
