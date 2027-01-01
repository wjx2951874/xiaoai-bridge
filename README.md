# xiaoai-bridge

把**小米AI音箱（L15A）**接到任意 OpenAI 兼容大模型（DeepSeek 等）上的桥接服务，跑在一台云服务器上，不需要刷机、不需要改固件。

## 为什么选这条路

| 方案 | 结论 |
|---|---|
| 刷机接管（Open-XiaoAI） | ❌ Open-XiaoAI 只支持小爱音箱 Pro（LX06）和 Xiaomi 智能音箱 Pro（OH2P），L15A 没有固件，强刷会变砖 |
| 小爱开放平台自定义技能 | ❌ 要 HTTPS 回调、要配 NLP 语料、要审核 |
| **云接口外挂（本项目）** | ✅ 读云端对话记录拿 ASR 文本 + 原生 TTS 播报，零改造 |

## 数据流

```
你说话 ──▶ 小米云 ──▶ 云端对话记录（userprofile 接口）
                              │
                    本服务每 1.5s 轮询
                              │
                    以「帮我 / 请 / 问一下 / 查一下」开头？
                              │ 是
                    LLM（OpenAI 兼容接口）
                              │
                    音箱原生 TTS 播报 ──▶ 你听到
```

## 已知限制（踩过的坑）

- **L15A / L16A / L17A 不认 `player_play_url`**：推送音频 URL 会返回成功但静默不出声，所以只能走原生 TTS 念文字。
- **小米接口必须走家宽出口**：云机房 IP 打小米登录接口会触发 `20024 用户行为被限制`。本项目用 Tailscale exit node + proxychains 把出口伪装成家里的宽带。
- **密码 + 短信验证码登录走不通**：OTP 能通过，但换登录态固定返回 `70016 登录验证失败`，改 `trust` 参数无效。必须走扫码拿 `passToken`。
- **对话记录接口 `deviceId` 必须填音箱自己的 ID**，填账号生成的随机 deviceId 会返回空数组。
- **记录顺序是最新在前**，取头部而不是尾部。

## 部署

服务器需要：Python 3.12+、`proxychains4`、能连 Tailscale exit node。

```bash
cd /opt/xiaoai
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env   # 填入模型 key
```

### 令牌

首次需要扫码登录拿 `passToken`：

```bash
proxychains4 -q -f proxychains.conf .venv/bin/python qr_login.py      # 生成 qr.png
# 用小米 App / 小爱音箱 App 扫码
proxychains4 -q -f proxychains.conf .venv/bin/python server_token_login.py
```

成功后令牌落在 `.mi.token`，之后自动复用。

### 常驻

```bash
cp xiaoai-bridge.service /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now xiaoai-bridge
tail -f /opt/xiaoai/bridge.log
```

## 配置（`.env`）

```ini
LLM_API_KEY=sk-...                     # 没有则降级为「复述模式」，用于验证链路
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=deepseek-flash
```

> 注意：`deepseek-chat` / `deepseek-reasoner` 已于 2026-07-24 退役，现行模型 id 是 `deepseek-flash` 和 `deepseek-v4-pro`，照抄老教程会 400。

## 文件说明

| 文件 | 作用 |
|---|---|
| `bridge.py` | **主服务**：轮询 → 判断触发词 → 调模型 → 播报 |
| `qr_login.py` | 服务器侧自助扫码，生成二维码并长轮询结果 |
| `server_token_login.py` | 用 `passToken` 换服务令牌并列出设备 |
| `conv.py` / `watch.py` | 读/盯云端对话记录，调试用 |
| `say.py` | 单次播报测试 |
| `ssh_remote.py` `push_any.py` `pull_any.py` | 密码 SSH 执行与文件传输工具 |
| `xiaoai-bridge.service` | systemd 单元 |

## 后续

`bridge.py` 的 `ask_llm()` 是唯一接模型的地方，往后接 MCP 只需要在这一层做意图路由 + 把结构化结果压成一两句口语再交给 TTS。
