"""通用文件上传：python push_any.py <本地路径> <远端路径>"""
import os
import sys

import paramiko


def main():
    if len(sys.argv) != 3:
        print("用法: push_any.py <本地路径> <远端路径>")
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
    sftp.put(sys.argv[1], sys.argv[2])
    size = sftp.stat(sys.argv[2]).st_size
    print(f"上传完成 {sys.argv[2]} ({size} 字节)")
    sftp.close()
    client.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
