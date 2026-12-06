"""临时统计插件：精确记录全量后端测试的总数与通过/失败/跳过/错误数。

仅用于 Wave 2.3 回归取数，放在 backend/tests 之外，不参与正常测试收集。
"""
import json


class TotalsPlugin:
    def __init__(self):
        self.total = 0
        self.passed = 0
        self.failed = 0
        self.skipped = 0
        self.error = 0
        self._seen = set()

    def pytest_collection_modifyitems(self, items):
        self.total = len(items)

    def pytest_runtest_logreport(self, report):
        # setup 阶段的 skip/fail 与 call 阶段结果去重
        key = (report.nodeid, report.when)
        if report.when == "call":
            if report.passed:
                self.passed += 1
            elif report.failed:
                self.failed += 1
            elif report.skipped:
                self.skipped += 1
        elif report.when == "setup" and report.skipped:
            self.skipped += 1
        elif report.when in ("setup", "teardown") and report.failed:
            self.error += 1

    def dump(self, path):
        data = {
            "total": self.total,
            "passed": self.passed,
            "failed": self.failed,
            "skipped": self.skipped,
            "error": self.error,
        }
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        return data
