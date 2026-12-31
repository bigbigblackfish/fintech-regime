#!/usr/bin/env python3
"""MinIO 业务对象导入（一次性容器，幂等）。

门条件：目标桶内对象数为 0 才导入；已有对象一律跳过（AGENTS §0-3）。

数据文件约定：
    /data/regime-raw.tar        —— tar，成员路径即对象键（可带桶名前缀）
    /data/regime-artifacts.tar  —— 同上，可选

tar 成员若以 `<桶名>/` 开头，则去前缀后写入该桶；否则写入 regime-raw。
数据目录缺失时成功退出，允许纯镜像演练。
"""
import os
import sys
import tarfile

from minio import Minio
from minio.error import S3Error

BUCKETS = ("regime-raw", "regime-artifacts")
DATA = "/data"


def log(msg: str) -> None:
    print(f"[minio-data-init] {msg}", flush=True)


def main() -> int:
    user = os.environ.get("MINIO_USER")
    pwd = os.environ.get("MINIO_PASSWORD")
    if not user or not pwd:
        log("缺 MINIO_USER / MINIO_PASSWORD，跳过")
        return 0

    tars = [f for f in sorted(os.listdir(DATA)) if f.endswith(".tar")] if os.path.isdir(DATA) else []
    if not tars:
        log("/data 下没有 *.tar，跳过（纯镜像演练）")
        return 0

    endpoint = (os.environ.get("MINIO_ENDPOINT") or "minio:9000").replace("http://", "").replace("https://", "")
    client = Minio(endpoint, access_key=user, secret_key=pwd, secure=False)

    # 门条件：任意一个目标桶已有对象即视为非空，整体跳过
    for b in BUCKETS:
        try:
            if not client.bucket_exists(b):
                log(f"桶 {b} 尚不存在，交由 minio-init 创建，跳过")
                return 0
            count = sum(1 for _ in client.list_objects(b, recursive=True))
        except S3Error as e:
            log(f"检查桶 {b} 失败：{e}，跳过")
            return 0
        if count > 0:
            log(f"桶 {b} 已有 {count} 个对象 → 判定非空，跳过导入")
            return 0

    uploaded = 0
    failed = 0
    for name in tars:
        path = os.path.join(DATA, name)
        default_bucket = "regime-artifacts" if "artifacts" in name else "regime-raw"
        log(f"导入 {name}（{os.path.getsize(path)//1048576} MB）→ 默认桶 {default_bucket}")
        try:
            with tarfile.open(path) as tf:
                for m in tf:
                    if not m.isfile():
                        continue
                    key = m.name.lstrip("./")
                    bucket = default_bucket
                    for b in BUCKETS:
                        if key.startswith(b + "/"):
                            bucket, key = b, key[len(b) + 1:]
                            break
                    if not key:
                        continue
                    src = tf.extractfile(m)
                    if src is None:
                        continue
                    size = m.size
                    client.put_object(bucket, key, src, size)
                    uploaded += 1
                    if uploaded % 50 == 0:
                        log(f"  已上传 {uploaded}")
        except (tarfile.TarError, S3Error) as e:
            log(f"  {name} 导入中断：{e}")
            failed += 1

    log(f"完成：上传 {uploaded} 个对象，失败批次 {failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
