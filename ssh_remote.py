"""通过密码 SSH 到服务器执行命令（云主机没装 sshpass，用 paramiko 代）。"""
import os
import sys

import paramiko

HOST = os.environ.get("SRV_HOST", "122.51.16.195")
USER = os.environ.get("SRV_USER", "root")


def main():
    if len(sys.argv) < 2:
        print("用法: ssh_remote.py '<命令>'")
        return 1
    password = os.environ.get("SRV_PASS")
    if not password:
        print("请先设置 SRV_PASS 环境变量")
        return 1

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(
        HOST,
        username=USER,
        password=password,
        timeout=12,
        look_for_keys=False,
        allow_agent=False,
    )
    _, stdout, stderr = client.exec_command(sys.argv[1], timeout=280)
    out = stdout.read().decode(errors="replace")
    err = stderr.read().decode(errors="replace")
    if out:
        print(out, end="")
    if err:
        print("[stderr]", err, end="")
    client.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
