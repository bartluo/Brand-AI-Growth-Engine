"""P0-A.1 V2: Redis + PostgreSQL + arq 环境探测。"""
import sys
sys.path.insert(0, ".")

import redis, psycopg2

# Redis
print("--- Redis ---")
try:
    r = redis.from_url("redis://127.0.0.1:6379")
    r.ping()
    print("  ✅ Redis 可连接")
    r.close()
except Exception as e:
    print(f"  ❌ Redis 不可用: {e}")

# PostgreSQL
print("\n--- PostgreSQL ---")
for pw in ["bage_dev_password", "", "postgres", "password"]:
    try:
        c = psycopg2.connect(host="127.0.0.1", port=5432, user="bage",
                             password=pw, dbname="bage")
        cur = c.cursor()
        cur.execute("SELECT datname FROM pg_database WHERE datistemplate = false")
        dbs = [r[0] for r in cur.fetchall()]
        print(f"  ✅ PostgreSQL 连接成功 pw={pw!r}, dbs={dbs}")

        # 检查 GrowthRetest 表
        cur.execute(
            "SELECT EXISTS (SELECT FROM information_schema.tables "
            "WHERE table_name = 'growth_retest')"
        )
        has_t = cur.fetchone()[0]
        print(f"  GrowthRetest 表存在: {has_t}")
        cur.close()
        c.close()
        break
    except Exception as e:
        print(f"  ⚠️ PostgreSQL pw={pw!r}: {type(e).__name__}")

# arq import
print("\n--- arq ---")
try:
    from arq import create_pool
    print("  ✅ arq import OK")
except Exception as e:
    print(f"  ❌ arq import fail: {e}")

# queue.py import
print("\n--- queue.py ---")
try:
    from app.worker import queue
    print("  ✅ queue.py import OK")
    print(f"  导出: {[x for x in dir(queue) if not x.startswith('_')]}")
except Exception as e:
    import traceback
    traceback.print_exc()
    print(f"  ❌ queue.py import fail")

print("\n--- Worker settings ---")
try:
    from app.worker.queue import WorkerSettings
    print(f"  functions={[f.__name__ for f in WorkerSettings.functions]}")
    print(f"  max_tries={WorkerSettings.max_tries}")
    print(f"  retry_jobs={WorkerSettings.retry_jobs}")
except Exception as e:
    print(f"  ❌ {e}")
