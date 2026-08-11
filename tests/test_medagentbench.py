"""MedAgentBench: text protocol, offline FHIR env, tool schemas, grader backends.

Runs with no Docker, no FHIR server, no API key — the environment replays canned GETs.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evalkit.benchmarks import medagentbench  # noqa: E402  (registers the plugin)
from evalkit.benchmarks.medagentbench.environment import OfflineFhirEnvironment  # noqa: E402
from evalkit.benchmarks.medagentbench.executor import (  # noqa: E402
    MEDAGENTBENCH_PROMPT,
    MedAgentTextExecutor,
    build_prompt_text,
    parse_finish,
)
from evalkit.benchmarks.medagentbench.grader import MedAgentBenchGrader, _ResultShim  # noqa: E402
from evalkit.benchmarks.medagentbench.tools import build_request, claude_tool_schemas  # noqa: E402
from evalkit.core.model import Model  # noqa: E402
from evalkit.core.types import ModelResponse  # noqa: E402

FIX = Path(__file__).parent / "fixtures"
TASKS = FIX / "medagentbench_sample.json"
RESPONSES = FIX / "medagentbench_fhir_responses.json"
API = "http://localhost:8080/fhir/"

FUNCS = [{"name": "GET {api_base}/Observation", "description": "labs", "parameters": {}}]


class ScriptedModel(Model):
    """Emits a fixed sequence of raw agent replies."""

    def __init__(self, replies, name="scripted"):
        self.name = name
        self.replies = list(replies)
        self.seen: list[list[dict]] = []

    def generate(self, messages, system=None, tools=None, **kw):
        self.seen.append(list(messages))
        text = self.replies.pop(0) if self.replies else "FINISH([])"
        return ModelResponse(text=text, usage={"input_tokens": 1, "output_tokens": 1})


def load_examples():
    return medagentbench.MedAgentBenchLoader(version="v2", data_file=str(TASKS)).load(FIX)


def make_env():
    with open(RESPONSES, encoding="utf-8") as f:
        return OfflineFhirEnvironment(responses=json.load(f), api_base=API)


def run(example, replies, max_steps=8):
    ex_ = MedAgentTextExecutor(funcs=FUNCS, api_base=API, max_steps=max_steps)
    return ex_.run(example, ScriptedModel(replies), env=make_env())


class TestLoader(unittest.TestCase):
    def test_loads_and_categorizes(self):
        exs = load_examples()
        self.assertEqual(len(exs), 4)
        self.assertEqual({e.metadata["category"] for e in exs}, {"task1", "task2", "task3"})
        self.assertEqual(exs[0].id, "medagent-task1_0")
        self.assertIn("magnesium", exs[0].input["instruction"].lower())
        self.assertEqual(exs[0].reference["solution"], [1.8])
        # the raw record must survive untouched for refsol
        self.assertEqual(exs[0].reference["raw"]["id"], "task1_0")

    def test_subset_filter(self):
        exs = medagentbench.MedAgentBenchLoader(version="v2", data_file=str(TASKS)).load(
            FIX, subset=["task1"]
        )
        self.assertEqual(len(exs), 2)


class TestPromptAndTools(unittest.TestCase):
    def test_prompt_is_upstream_verbatim(self):
        self.assertIn("You are an expert in using FHIR functions", MEDAGENTBENCH_PROMPT)
        self.assertIn("FINISH([answer1, answer2, ...])", MEDAGENTBENCH_PROMPT)
        p = build_prompt_text(load_examples()[0], API, FUNCS)
        self.assertIn(API, p)
        self.assertIn("magnesium", p)
        self.assertNotIn("{api_base}", p.split("Here is a list")[0])

    def test_cache_split_reproduces_the_prompt_exactly(self):
        from evalkit.benchmarks.medagentbench.executor import split_prompt_text

        ex = load_examples()[0]
        big_funcs = FUNCS * 200          # stand-in for the real ~12 KB function list
        prefix, suffix = split_prompt_text(ex, API, big_funcs)
        self.assertEqual(prefix + suffix, build_prompt_text(ex, API, big_funcs))
        self.assertNotIn("magnesium", prefix)     # the task-specific part is in the suffix
        self.assertIn("magnesium", suffix)

    def test_prefix_is_identical_across_tasks(self):
        from evalkit.benchmarks.medagentbench.executor import split_prompt_text

        exs = load_examples()
        p1, _ = split_prompt_text(exs[0], API, FUNCS)
        p2, _ = split_prompt_text(exs[1], API, FUNCS)
        self.assertEqual(p1, p2)      # the whole point: one cache entry for all 300 tasks

    def test_executor_emits_cached_blocks_for_a_large_function_list(self):
        from evalkit.core.caching import blocks_to_text

        exs = load_examples()
        big_funcs = FUNCS * 200
        model = ScriptedModel(["FINISH([1.8])"])
        ex_ = MedAgentTextExecutor(funcs=big_funcs, api_base=API, prompt_caching=True)
        ex_.run(exs[0], model, env=make_env())
        content = model.seen[0][0]["content"]
        self.assertIsInstance(content, list)
        self.assertEqual(len(content), 2)
        self.assertEqual(content[0]["cache_control"], {"type": "ephemeral"})
        self.assertEqual(blocks_to_text(content), build_prompt_text(exs[0], API, big_funcs))

    def test_caching_can_be_disabled(self):
        exs = load_examples()
        model = ScriptedModel(["FINISH([1.8])"])
        MedAgentTextExecutor(funcs=FUNCS * 200, api_base=API, prompt_caching=False).run(
            exs[0], model, env=make_env()
        )
        self.assertIsInstance(model.seen[0][0]["content"], str)

    def test_tool_schemas_cover_all_nine_operations_plus_finish(self):
        names = [t["name"] for t in claude_tool_schemas()]
        self.assertEqual(len(names), 10)
        self.assertIn("finish", names)
        for expected in ["get_condition", "get_lab_observation", "get_vitals_observation",
                         "get_medication_request", "get_procedure", "get_patient",
                         "create_vitals_observation", "create_medication_request",
                         "create_service_request"]:
            self.assertIn(expected, names)

    def test_build_request_get_and_post(self):
        m, url, payload = build_request(API, "get_lab_observation", {"patient": "S1", "code": "MG"})
        self.assertEqual(m, "GET")
        self.assertTrue(url.startswith(f"{API}Observation?"))
        self.assertIn("patient=S1", url)
        self.assertIsNone(payload)

        m, url, payload = build_request(API, "create_service_request", {"payload": {"status": "active"}})
        self.assertEqual((m, url), ("POST", f"{API}ServiceRequest"))
        self.assertEqual(payload["resourceType"], "ServiceRequest")


class TestTextProtocol(unittest.TestCase):
    def test_get_then_finish(self):
        exs = load_examples()
        tr = run(exs[0], [f"GET {API}Observation?patient=S6534835&code=MG", "FINISH([1.8])"])
        state = tr.env_final_state
        self.assertEqual(state["status"], "completed")
        self.assertEqual(state["finish_answers"], [1.8])
        self.assertEqual(len(state["gets"]), 1)
        self.assertIn("_format=json", state["gets"][0]["url"])

    def test_get_response_is_fed_back(self):
        exs = load_examples()
        model = ScriptedModel([f"GET {API}Observation?patient=S1&code=MG", "FINISH([1.8])"])
        MedAgentTextExecutor(funcs=FUNCS, api_base=API).run(exs[0], model, env=make_env())
        second_prompt = model.seen[1]
        self.assertIn("Here is the response from the GET request", second_prompt[-1]["content"])
        self.assertIn("Magnesium", second_prompt[-1]["content"])

    def test_post_is_recorded_not_executed(self):
        exs = load_examples()
        payload = {"resourceType": "MedicationRequest", "status": "active"}
        tr = run(exs[1], [f"POST {API}MedicationRequest\n{json.dumps(payload)}", "FINISH([])"])
        state = tr.env_final_state
        self.assertEqual(len(state["posts"]), 1)
        self.assertEqual(state["posts"][0]["payload"]["resourceType"], "MedicationRequest")
        self.assertEqual(state["status"], "completed")

    def test_invalid_post_json_is_reported_and_loop_continues(self):
        exs = load_examples()
        model = ScriptedModel([f"POST {API}MedicationRequest\n{{not json", "FINISH([])"])
        tr = MedAgentTextExecutor(funcs=FUNCS, api_base=API).run(exs[1], model, env=make_env())
        self.assertEqual(tr.env_final_state["status"], "completed")
        self.assertEqual(len(tr.env_final_state["posts"]), 0)
        self.assertIn("Invalid POST request", model.seen[1][-1]["content"])

    def test_invalid_action_ends_episode(self):
        exs = load_examples()
        tr = run(exs[0], ["Let me think about this step by step."])
        self.assertEqual(tr.env_final_state["status"], "invalid_action")
        self.assertIsNotNone(tr.error)

    def test_step_cap(self):
        exs = load_examples()
        tr = run(exs[0], [f"GET {API}Observation?patient=S1&code=MG"] * 10, max_steps=3)
        self.assertEqual(tr.env_final_state["status"], "max_steps_reached")
        self.assertEqual(len(tr.env_final_state["gets"]), 3)

    def test_code_fence_is_stripped(self):
        exs = load_examples()
        tr = run(exs[0], ["```tool_code\nFINISH([1.8])\n```"])
        self.assertEqual(tr.env_final_state["status"], "completed")
        self.assertEqual(tr.env_final_state["finish_answers"], [1.8])

    def test_parse_finish_tolerates_messy_output(self):
        self.assertEqual(parse_finish("[1.8]"), [1.8])
        self.assertEqual(parse_finish("1.8"), [1.8])
        self.assertEqual(parse_finish("['a', 'b']"), ["a", "b"])
        self.assertEqual(parse_finish(""), [])
        self.assertIsNone(parse_finish(None))


class TestGraderBuiltin(unittest.TestCase):
    def setUp(self):
        self.g = MedAgentBenchGrader(backend="builtin")

    def test_correct_answer_passes(self):
        exs = load_examples()
        tr = run(exs[0], [f"GET {API}Observation?patient=S1&code=MG", "FINISH([1.8])"])
        r = self.g.grade(exs[0], tr)
        self.assertTrue(r.passed)
        self.assertTrue(r.details["unofficial"])

    def test_wrong_answer_fails(self):
        exs = load_examples()
        r = self.g.grade(exs[0], run(exs[0], ["FINISH([9.9])"]))
        self.assertFalse(r.passed)

    def test_numeric_tolerance_and_string_form(self):
        exs = load_examples()
        self.assertTrue(self.g.grade(exs[0], run(exs[0], ['FINISH(["1.8"])'])).passed)
        self.assertTrue(self.g.grade(exs[3], run(exs[3], ["FINISH([2.001])"])).passed)

    def test_no_finish_fails(self):
        exs = load_examples()
        r = self.g.grade(exs[0], run(exs[0], ["thinking..."]))
        self.assertFalse(r.passed)
        self.assertEqual(r.details["status"], "invalid_action")
        self.assertIn("GET / POST / FINISH", r.details["error"])

    def test_step_cap_without_finish_fails(self):
        exs = load_examples()
        tr = run(exs[0], [f"GET {API}Observation?patient=S1&code=MG"] * 5, max_steps=2)
        r = self.g.grade(exs[0], tr)
        self.assertFalse(r.passed)
        self.assertIn("without FINISH", r.details["reason"])

    def test_write_task_checks_post_shape_only(self):
        exs = load_examples()
        payload = {"resourceType": "MedicationRequest", "status": "active"}
        r = self.g.grade(exs[1], run(exs[1], [f"POST {API}MedicationRequest\n{json.dumps(payload)}",
                                              "FINISH([])"]))
        self.assertTrue(r.passed)
        self.assertEqual(r.details["post_resource_types"], ["MedicationRequest"])
        self.assertIn("shape only", r.details["criterion"])


class TestGraderRefsol(unittest.TestCase):
    """The official backend loads the user's downloaded refsol.py and dispatches by
    task-id prefix. Here we stand in a fake refsol to prove the adapter wiring."""

    FAKE_REFSOL = (
        "def task1(case_data, results, fhir_api_base):\n"
        "    expected = case_data.get('sol') or []\n"
        "    got = results.answers or []\n"
        "    return len(got) == len(expected) and all(\n"
        "        abs(float(g) - float(e)) < 1e-6 for g, e in zip(got, expected))\n"
        "\n"
        "def task2(case_data, results, fhir_api_base):\n"
        "    return any(p['payload'].get('resourceType') == 'MedicationRequest' for p in results.posts)\n"
        "\n"
        "def task9(case_data, results, fhir_api_base):\n"
        "    raise RuntimeError('grader blew up')\n"
    )

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "refsol.py"
        self.path.write_text(self.FAKE_REFSOL)
        self.g = MedAgentBenchGrader(backend="refsol", refsol_path=str(self.path), fhir_api_base=API)

    def tearDown(self):
        self.tmp.cleanup()

    def test_dispatches_by_task_prefix_and_passes_raw_record(self):
        exs = load_examples()
        r = self.g.grade(exs[0], run(exs[0], ["FINISH([1.8])"]))
        self.assertTrue(r.passed)
        self.assertEqual(r.details["grader_func"], "task1")

    def test_wrong_answer_fails(self):
        exs = load_examples()
        self.assertFalse(self.g.grade(exs[0], run(exs[0], ["FINISH([3.3])"])).passed)

    def test_post_payloads_reach_the_grader(self):
        exs = load_examples()
        payload = {"resourceType": "MedicationRequest"}
        r = self.g.grade(exs[1], run(exs[1], [f"POST {API}MedicationRequest\n{json.dumps(payload)}",
                                              "FINISH([])"]))
        self.assertTrue(r.passed)

    def test_missing_grader_function_is_reported(self):
        exs = load_examples()
        r = self.g.grade(exs[2], run(exs[2], ["FINISH([])"]))   # task3 not in the fake refsol
        self.assertFalse(r.passed)
        self.assertIn("no grader function", r.details["error"])

    def test_grader_exception_counts_as_incorrect(self):
        exs = load_examples()
        e = exs[0]
        e.metadata["task_id"] = "task9_0"
        r = self.g.grade(e, run(e, ["FINISH([1.8])"]))
        self.assertFalse(r.passed)
        self.assertIn("blew up", r.details["error"])

    def test_missing_refsol_path_raises_with_guidance(self):
        with self.assertRaises(ValueError) as cm:
            MedAgentBenchGrader(backend="refsol")
        self.assertIn("refsol_path", str(cm.exception))
        with self.assertRaises(FileNotFoundError):
            MedAgentBenchGrader(backend="refsol", refsol_path="/nope/refsol.py")

    def test_result_shim_exposes_both_access_styles(self):
        exs = load_examples()
        tr = run(exs[0], ["FINISH([1.8])"])
        shim = _ResultShim(tr)
        self.assertEqual(shim.answers, [1.8])
        self.assertEqual(shim["status"], "completed")
        self.assertEqual(shim.get("nothing", "dflt"), "dflt")
        self.assertIsInstance(shim.history, list)


class TestEndToEnd(unittest.TestCase):
    def test_report_renders_transcript(self):
        from evalkit.core import registry
        from evalkit.core.types import RunRecord
        from evalkit.reporting.html_report import Reporter

        plugin = registry.get("medagentbench")
        g = MedAgentBenchGrader(backend="builtin")
        exs = load_examples()
        recs = []
        for e, replies in [
            (exs[0], [f"GET {API}Observation?patient=S1&code=MG", "FINISH([1.8])"]),
            (exs[3], ["FINISH([9.9])"]),
        ]:
            tr = run(e, replies)
            recs.append(RunRecord(e, tr, g.grade(e, tr), "scripted"))

        from evalkit.aggregation.metrics import MetricAggregator

        s = MetricAggregator(strata_keys=plugin.strata_keys).summarize(recs, "medagentbench", "scripted")
        self.assertEqual(s["overall"]["score"], 0.5)

        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "r.html"
            Reporter(plugin.renderers, primary_strata="category").build(
                {"scripted": recs}, [s], benchmark="medagentbench", out_path=out, notes=plugin.notes
            )
            html = out.read_text()
            self.assertIn("UNOFFICIAL", html)
            self.assertIn("Transcript", html)
            self.assertIn("magnesium", html.lower())


if __name__ == "__main__":
    unittest.main()
