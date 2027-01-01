"""再播一遍，并把音量调高、顺便查播放状态，判断是真出声还是静默成功。"""
import asyncio

from miservice import MiAccount, MiNAService

TEXT = "你好家鑫，我是新接入的助手，这句是我念的。听到请回个话。"


async def main():
    account = MiAccount(None, "", "", token_store="/opt/xiaoai/.mi.token")
    mina = MiNAService(account)
    dev = (await mina.device_list())[0]
    did = dev["deviceID"]

    print(f"设备 {dev.get('name')} / {dev.get('hardware')}", flush=True)
    print(f"[音量] 设置 65 -> {await mina.player_set_volume(did, 65)}", flush=True)
    print(f"[TTS] {await mina.text_to_speech(did, TEXT)}", flush=True)
    await asyncio.sleep(3)
    print(f"[状态] {await mina.player_get_status(did)}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
