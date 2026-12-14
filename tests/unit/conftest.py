from pathlib import Path

import pytest

from mcpbudget import suite


@pytest.fixture
def comparison_plan() -> suite.WorkloadExecutionPlan:
    path = Path(__file__).parents[1] / "fixtures" / "suite_v2.toml"
    return suite.build_workload_plan(*suite.load_suite_config(path))
