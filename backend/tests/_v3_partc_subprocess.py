"""P0-A.1 V3 Part C: 用 subprocess 隔离验证 create_app() 阻断。

main.py line 121 有 module 级 app = create_app()，
Python import 时会立即执行导致 RuntimeError 穿透当前进程。
用 subprocess 可以隔离。
"""
import subprocess, sys, os, json

results = []
def t(name, ok, detail=""):
    m = "✅" if ok else "❌"
    print(f"  {m} {name}")
    if detail: print(f"     {detail}")
    results.append({"name": name, "pass": ok, "detail": detail})

print("=" * 70)
print("V3 FINAL Part C: subprocess create_app() 阻断验证")
print("=" * 70)

def run_subprocess(env_overrides: dict, label: str, check_db_pw: bool = True):
    """运行 python -c 'import app.main; app.main.create_app()' 并捕获结果。"""
    code = "import app.main; app.main.create_app()"
    env = os.environ.copy()
    env.update({k: v for k, v in env_overrides.items()})
    env["PYTHONPATH"] = "."

    proc = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        cwd=os.path.join(os.path.dirname(__file__), ".."),
        capture_output=True, text=True, timeout=15,
    )
    combined = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode, combined

# C.1 prod + empty → 必须 returncode != 0 且含 POSTGRES_PASSWORD
rc, out = run_subprocess({
    "APP_ENV": "prod", "POSTGRES_PASSWORD": "",
    "JWT_SECRET": "not-default-123", "RBAC_STRICT": "true",
    "CORS_ORIGINS": "https://app.example.com",
}, "C.1 prod+empty")
has_pw = "POSTGRES_PASSWORD" in out or "DB密码" in out or "非空" in out
print(f"     returncode={rc}, has_pw_error={has_pw}")
t("C.1 prod + empty → create_app() 被阻断（含 POSTGRES_PASSWORD）",
  rc != 0 and has_pw, out[out.rfind("RuntimeError"):out.rfind("RuntimeError")+200] if "RuntimeError" in out else "")

# C.2 prod + bage_dev_password → 必须阻断
rc, out = run_subprocess({
    "APP_ENV": "prod", "POSTGRES_PASSWORD": "bage_dev_password",
    "JWT_SECRET": "not-default-123", "RBAC_STRICT": "true",
    "CORS_ORIGINS": "https://app.example.com",
}, "C.2 prod+default")
has_pw = "POSTGRES_PASSWORD" in out or "bage_dev_password" not in out  # error 消息里不能有密码值
print(f"     returncode={rc}, has_pw_error={'POSTGRES_PASSWORD' in out}, error_has_secret={'bage_dev_password' in out}")
t("C.2 prod + default_dev_password → 被阻断 + 错误不含密码值",
  rc != 0 and "POSTGRES_PASSWORD" in out and "bage_dev_password" not in out)

# C.3 dev + 默认密码 → returncode == 0（放行）
rc, out = run_subprocess({
    "APP_ENV": "dev", "POSTGRES_PASSWORD": "bage_dev_password",
}, "C.3 dev+default")
print(f"     returncode={rc}, last_200={out[-200:]}")
t("C.3 dev + default_dev_password → 放行 (returncode=0)", rc == 0)

# C.4 prod + strong + 其他都对 → returncode == 0（放行）
rc, out = run_subprocess({
    "APP_ENV": "prod", "POSTGRES_PASSWORD": "Str0ngP@ssw0rd!2026",
    "JWT_SECRET": "not-default-secret-key",
    "RBAC_STRICT": "true",
    "CORS_ORIGINS": "https://app.example.com",
}, "C.4 prod+strong")
print(f"     returncode={rc}, tail={out[-200:]}")
t("C.4 prod + strong → 放行 (returncode=0)", rc == 0,
  f"tail={out[-150:]}")

# C.5 prod + strong + 其他都对 → 检查启动日志是否泄露密码
rc, out = run_subprocess({
    "APP_ENV": "prod", "POSTGRES_PASSWORD": "Str0ngP@ssw0rd!2026",
    "JWT_SECRET": "not-default-secret-key",
    "RBAC_STRICT": "true",
    "CORS_ORIGINS": "https://app.example.com",
}, "C.5 leak")
leak = any(x in out for x in ["Str0ngP@ss", "bage_dev_password", "postgres://"])
t("C.5 启动日志不含密码值/连接串", not leak, f"泄漏? {leak}")

# 汇总
print("\n" + "=" * 70)
print("V3 PART C 汇总")
print("=" * 70)
passes = sum(1 for r in results if r["pass"])
for r in results:
    print(f"  {'✅' if r['pass'] else '❌'} {r['name']}")
print(f"\n  PASS: {passes}/{len(results)}")

with open(os.path.join(os.path.dirname(__file__), "_v3_partc_results.json"), "w") as f:
    json.dump(results, f, indent=2, ensure_ascii=False, default=str)
