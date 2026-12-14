"""显式离线迁移发布凭证；默认只计数，--apply 才在单一事务中更新。"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings
from app.security import credential_crypto as crypto


_COUNT = text("SELECT count(*) FROM publishing_connections WHERE credential_ciphertext LIKE 'v1.%'")
_ROWS = text("SELECT id, credential_ciphertext FROM publishing_connections WHERE credential_ciphertext LIKE 'v1.%' FOR UPDATE")
_UPDATE = text("UPDATE publishing_connections SET credential_ciphertext = :new WHERE id = :id AND credential_ciphertext = :old")


def migrate(*, apply: bool = False) -> int:
    """返回 v1 行数；任何失败均由事务上下文回滚。"""
    engine = create_engine(settings.database_url)
    try:
        with engine.begin() as connection:
            if not apply:
                return connection.execute(_COUNT).scalar_one()

            legacy_key = os.environ.get("PUBLISHING_CREDENTIAL_LEGACY_KEY")
            new_key = os.environ.get("PUBLISHING_CREDENTIAL_ENCRYPTION_KEY")
            if not legacy_key or not new_key:
                raise ValueError("--apply 需要 PUBLISHING_CREDENTIAL_LEGACY_KEY 和 PUBLISHING_CREDENTIAL_ENCRYPTION_KEY 环境变量")
            crypto._decode_key(new_key)
            if new_key == crypto._DEV_KEY:
                raise ValueError("迁移禁止使用开发默认 AES 密钥")
            if legacy_key == new_key:
                raise ValueError("新旧密钥不得相同")
            settings.publishing_credential_encryption_key = new_key
            rows = connection.execute(_ROWS).all()
            for row in rows:
                encrypted = crypto.migrate_v1_secret(row.credential_ciphertext, legacy_key)
                if connection.execute(_UPDATE, {"new": encrypted, "id": row.id, "old": row.credential_ciphertext}).rowcount != 1:
                    raise RuntimeError("迁移行更新失败")
            return len(rows)
    finally:
        engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="离线迁移发布凭证；默认仅统计 v1 行数")
    parser.add_argument("--apply", action="store_true", help="显式执行事务迁移")
    args = parser.parse_args()
    try:
        count = migrate(apply=args.apply)
    except Exception:
        print("迁移失败，事务已回滚；检查数据库、环境变量或旧密钥（不输出敏感数据）", file=sys.stderr)
        return 1
    print(f"{'已迁移' if args.apply else '待迁移'} v1 凭证数量：{count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
