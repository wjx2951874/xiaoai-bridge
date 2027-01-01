"""从服务器取回文件：python pull_any.py <远端路径> <本地路径>"""
import os
import sys

import paramiko


def main():
    if len(sys.argv) != 3:
        print("用法: pull_any.py <远端路径> <本地路径>")
        return 1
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
    sftp.get(sys.argv[1], sys.argv[2])
    print(f"取回 {sys.argv[1]} -> {sys.argv[2]}")
    sftp.close()
    client.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
