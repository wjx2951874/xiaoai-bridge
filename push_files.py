"""把本地文件推到服务器。"""
import os
import sys

import paramiko

FILES = [
    ("server_login.py", "/opt/xiaoai/server_login.py"),
    ("proxychains.conf", "/opt/xiaoai/proxychains.conf"),
    (".env", "/opt/xiaoai/.env"),
]


def main():
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(
        os.environ.get("SRV_HOST", "122.51.16.195"),
        username=os.environ.get("SRV_USER", "root"),
        password=os.environ["SRV_PASS"],
        timeout=12,
        look_for_keys=False,
        allow_agent=False,
    )
    sftp = client.open_sftp()
    for src, dst in FILES:
        sftp.put(src, dst)
        print(f"上传 {src} -> {dst}")
    sftp.chmod("/opt/xiaoai/.env", 0o600)
    sftp.close()
    client.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
