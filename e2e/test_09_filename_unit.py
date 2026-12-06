"""E2E-09（单元级部分）：Content-Disposition 文件名解析与危险字符清理。

说明（与真实浏览器下载测试区分）：
- 本文件不启动浏览器、不触网，只对 frontend/src/lib/api.ts 中
  parseContentDisposition / sanitizeFilename 的**等价算法**做独立 Python 移植并验证。
- 算法逐行对照 TS 源码翻译，仅用于验证解析规则本身；真实下载的文件名断言在
  browser_auth.py / browser_export.py 中通过 Playwright 完成。
- 不 import、不修改任何前端业务代码。
"""
from __future__ import annotations

import re
from urllib.parse import unquote


def sanitize_filename(name: str) -> str:
    """对应 api.ts: sanitizeFilename。"""
    trimmed = re.sub(r'^["\']|["\']$', "", name.strip())
    base = re.split(r"[\\/]", trimmed)[-1]
    cleaned = re.sub(r"[\x00-\x1f]", "", base).strip()
    return cleaned


def parse_content_disposition(disposition: str | None, fallback: str) -> str:
    """对应 api.ts: parseContentDisposition（filename* RFC5987 优先）。"""
    if not disposition:
        return fallback

    star = re.search(r"filename\*\s*=\s*([^;]+)", disposition, flags=re.IGNORECASE)
    if star:
        raw = re.sub(r'^["\']|["\']$', "", star.group(1).strip())
        idx = raw.find("'")
        if idx >= 0:
            value = raw[raw.find("'", idx + 1) + 1:]
        else:
            value = raw
        try:
            decoded = unquote(value)
            safe = sanitize_filename(decoded)
            if safe:
                return safe
        except Exception:
            pass

    plain = re.search(r"filename\s*=\s*([^;]+)", disposition, flags=re.IGNORECASE)
    if plain:
        safe = sanitize_filename(plain.group(1))
        if safe:
            return safe

    return fallback


def run() -> list[dict]:
    cases = [
        ("plain filename", 'attachment; filename="report.csv"', "report.csv"),
        ("filename* utf8 percent-encoded",
         "attachment; filename*=UTF-8''report%20test.csv", "report test.csv"),
        ("filename* wins over filename",
         'attachment; filename="old.md"; filename*=UTF-8\'\'new%20%E6%8A%A5%E5%91%8A.json',
         "new 报告.json"),
        ("chinese utf8 filename*",
         "attachment; filename*=UTF-8''%E6%8A%A5%E5%91%8A%E5%AF%BC%E5%87%BA.md",
         "报告导出.md"),
        ("missing header -> fallback", None, "report.json"),
        ("empty header -> fallback", "", "report.json"),
        ("path traversal stripped",
         'attachment; filename="../../etc/passwd.csv"', "passwd.csv"),
        ("deep path traversal stripped",
         'attachment; filename="../../../../var/log/app.log"', "app.log"),
        ("backslash path stripped",
         'attachment; filename="C:\\\\Windows\\\\win.ini"', "win.ini"),
        ("control chars removed",
         'attachment; filename="report\x00\x01.csv"', "report.csv"),
        ("plain filename fallback when star undecodable path empty",
         'attachment; filename="data.csv"; filename*=UTF-8\'\'%2F%2F%2F',
         "data.csv"),
        ("quotes trimmed", 'attachment; filename=\'quoted.md\'', "quoted.md"),
    ]
    results = []
    for title, header, expected in cases:
        fallback = "report.json" if (header is None or header == "") else "report.download"
        got = parse_content_disposition(header, fallback)
        results.append({
            "id": "E2E-09-UNIT",
            "case": title,
            "header": header,
            "expected": expected,
            "actual": got,
            "passed": got == expected,
        })
    return results


if __name__ == "__main__":
    rows = run()
    for r in rows:
        flag = "PASS" if r["passed"] else "FAIL"
        print(f"[{flag}] {r['case']}: got={r['actual']!r}")
    print(f"\n{sum(r['passed'] for r in rows)}/{len(rows)} unit cases passed")
