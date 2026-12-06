import json
import sys

sys.path.insert(0, r"d:\Brand AI Growth Engine\e2e\artifacts")
import pytest
from w23_totals_plugin import TotalsPlugin

plugin = TotalsPlugin()
rc = pytest.main(
    ["tests/test_stage17_wave2_3_cors_exposed_headers.py", "-p", "no:warnings", "-q"],
    plugins=[plugin],
)
data = plugin.dump(r"d:\Brand AI Growth Engine\e2e\artifacts\w23_module_totals.json")
data["exit_code"] = rc
print("TOTALS_JSON " + json.dumps(data, ensure_ascii=False))
