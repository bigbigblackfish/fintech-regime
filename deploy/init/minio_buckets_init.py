"""MinIO 桶首启初始化（compose minio-init 一次性容器）。

幂等：已存在则跳过。逻辑取自 deploy/seed/seed_infra.sh 的建桶段，
在 ingestion-worker 镜像内运行（自带 minio SDK，无需联网安装）。
"""
import os
import sys

from minio import Minio


def main() -> int:
    endpoint = os.environ.get("MINIO_ENDPOINT", "minio:9000")
    endpoint = endpoint.replace("http://", "").replace("https://", "")
    user = os.environ.get("MINIO_USER")
    password = os.environ.get("MINIO_PASSWORD")
    if not user or not password:
        print("[minio-init] 缺 MINIO_USER / MINIO_PASSWORD 环境变量", file=sys.stderr)
        return 1

    client = Minio(endpoint, access_key=user, secret_key=password, secure=False)

    buckets = [
        ("regime-artifacts", "状态判定报告 / 证据链快照"),
        ("regime-raw", "原始落盘数据（合规可审计）"),
    ]
    for name, desc in buckets:
        if client.bucket_exists(name):
            print(f"[minio-init] {name} 已存在，跳过")
        else:
            client.make_bucket(name)
            print(f"[minio-init] {name} 已创建 — {desc}")
    print("[minio-init] 完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
