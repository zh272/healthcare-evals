"""The budget stop must abort the run, not be swallowed as a per-example failure.

Every executor and the judge grader wrap model calls in broad `except Exception`
handlers so one bad example can't kill a 1,100-example run. BudgetExceeded has to
escape those handlers — otherwise a run that hits its cap would quietly score every
remaining example 0 and report a meaningless number while still burning through
retries.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evalkit.benchmarks.healthbench.grader import HealthBenchGrader  # noqa: E402
from evalkit.benchmarks.medagentbench.environment import OfflineFhirEnvironment  # noqa: E402
from evalkit.benchmarks.medagentbench.executor import MedAgentTextExecutor  # noqa: E402
from evalkit.core.executor import AgentLoopExecutor, SingleTurnExecutor  # noqa: E402
from evalkit.core.model import Model  # noqa: E402
from evalkit.core.pricing import BudgetExceeded  # noqa: E402
from evalkit.core.types import Example, ExecutionTrace, ModelResponse  # noqa: E402


class BrokeModel(Model):
    name = "broke"

    def generate(self, messages, system=None, tools=None, **kw):
        raise BudgetExceeded("out of money")


class FlakyModel(Model):
    """A normal transient failure — this one *should* be caught and recorded."""

    name = "flaky"

    def generate(self, messages, system=None, tools=None, **kw):
        raise RuntimeError("transient API blip")


EX = Example(id="e1", input={"messages": [{"role": "user", "content": "q"}],
                             "instruction": "do a thing", "context": "ctx"},
             reference={"rubrics": [{"criterion": "c", "points": 1, "tags": []}]},
             metadata={"task_id": "task1_0", "category": "task1"})


class TestBudgetPropagates(unittest.TestCase):
    def test_single_turn_executor(self):
        ex_ = SingleTurnExecutor(lambda e: (None, [{"role": "user", "content": "hi"}]))
        with self.assertRaises(BudgetExceeded):
            ex_.run(EX, BrokeModel())

    def test_agent_loop_executor(self):
        ex_ = AgentLoopExecutor(
            prompt_builder=lambda e: (None, [{"role": "user", "content": "hi"}]),
            tools=[{"name": "t", "description": "d", "input_schema": {"type": "object"}}],
        )
        with self.assertRaises(BudgetExceeded):
            ex_.run(EX, BrokeModel(), env=OfflineFhirEnvironment())

    def test_medagent_text_executor(self):
        ex_ = MedAgentTextExecutor(funcs=[], api_base="http://x/")
        with self.assertRaises(BudgetExceeded):
            ex_.run(EX, BrokeModel(), env=OfflineFhirEnvironment())

    def test_healthbench_judge(self):
        g = HealthBenchGrader(BrokeModel(), max_workers=1)
        trace = ExecutionTrace(example_id="e1", final_output=ModelResponse(text="answer"))
        with self.assertRaises(BudgetExceeded):
            g.grade(EX, trace)


class TestOrdinaryErrorsAreStillCaught(unittest.TestCase):
    def test_single_turn_records_the_failure_instead_of_raising(self):
        ex_ = SingleTurnExecutor(lambda e: (None, [{"role": "user", "content": "hi"}]))
        trace = ex_.run(EX, FlakyModel())
        self.assertIn("transient API blip", trace.error)

    def test_judge_records_the_failure_instead_of_raising(self):
        g = HealthBenchGrader(FlakyModel(), max_workers=1, judge_retries=1)
        trace = ExecutionTrace(example_id="e1", final_output=ModelResponse(text="answer"))
        r = g.grade(EX, trace)
        self.assertEqual(r.details["judge_errors"], 1)


if __name__ == "__main__":
    unittest.main()
