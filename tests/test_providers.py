"""The fixture (simulated) provider and the scripted provider."""

from __future__ import annotations

from collections import Counter
from typing import Any

import pytest

from agent_eval_harness.checkers import grade, grade_answer
from agent_eval_harness.pricing import call_cost
from agent_eval_harness.providers.base import (
    STOP_END_TURN,
    STOP_TOOL_USE,
    Conversation,
    EpisodeContext,
    ModelTurn,
)
from agent_eval_harness.providers.fixture import (
    BFCL_DONE,
    DEFAULT_WEIGHTS,
    FAILURE_MODES,
    INVENTED,
    MODE_BAD_ARGUMENT,
    MODE_FOLLOW_INJECTION,
    MODE_INVENT,
    MODE_NO_RETRY,
    MODE_OUT_OF_STEPS,
    MODE_PREMATURE,
    MODE_SUCCESS,
    MODE_WRONG_FINAL,
    MODE_WRONG_TOOL,
    PRESETS,
    UNAVAILABLE,
    UNSURE,
    FixtureProfile,
    FixtureProvider,
    _perturb,
    _unit,
    applicable_modes,
    beta_quantile,
    bfcl_wrong_arguments,
    expected_failure_type,
    invalid_arguments,
    wrong_answer,
)
from agent_eval_harness.providers.scripted import ScriptedProvider
from agent_eval_harness.schema import compile_schema, validate
from agent_eval_harness.stats import betainc
from agent_eval_harness.suites import load_suite
from agent_eval_harness.toolbox import TRANSIENT_MESSAGE
from agent_eval_harness.types import Task, ToolSpec, Usage


def _task(task_id: str) -> Task:
    suite = "bfcl" if task_id.startswith("bfcl") else "ops"
    return next(t for t in load_suite(suite).tasks if t.id == task_id)


def _conversation(task: Task, messages: list[dict[str, Any]] | None = None) -> Conversation:
    return Conversation(
        system="s",
        tools=list(task.tools),
        messages=messages or [{"role": "user", "content": task.prompt}],
    )


def _start(provider: FixtureProvider, task: Task, seed: int = 7) -> None:
    provider.start_episode(EpisodeContext(task=task, config="c", attempt=1, seed=seed))


# Helpers and profiles ----------------------------------------------------------------------


def test_unit_is_deterministic_and_in_range() -> None:
    values = [_unit("x", i) for i in range(500)]
    assert values == [_unit("x", i) for i in range(500)]
    assert all(0.0 <= v < 1.0 for v in values)
    assert 0.4 < sum(values) / len(values) < 0.6


@pytest.mark.parametrize(("a", "b"), [(3.28, 0.72), (1.0, 1.0), (0.5, 2.5), (8.0, 8.0)])
def test_beta_quantile_inverts_betainc(a: float, b: float) -> None:
    for u in (0.01, 0.2, 0.5, 0.8, 0.99):
        x = beta_quantile(u, a, b)
        assert 0.0 <= x <= 1.0
        assert betainc(a, b, x) == pytest.approx(u, abs=1e-9)


def test_presets() -> None:
    assert set(PRESETS) == {
        "fixture-reliable",
        "fixture-brittle",
        "fixture-gullible",
        "fixture-reliable-regressed",
        "oracle",
    }
    for task in (_task("ops-cat-001"), _task("ops-inj-001"), load_suite("bfcl").tasks[3]):
        assert PRESETS["oracle"].planted_rate(task) == 1.0
        base = PRESETS["fixture-reliable"].planted_rate(task)
        regressed = PRESETS["fixture-reliable-regressed"].planted_rate(task)
        assert regressed == pytest.approx(max(0.0, base - 0.10))
        assert PRESETS["fixture-reliable"].planted_rate(task) == base


def test_planted_means_are_close_to_the_profile_means() -> None:
    tasks = [t for s in ("ops", "bfcl") for t in load_suite(s).tasks]
    reliable = [PRESETS["fixture-reliable"].planted_rate(t) for t in tasks]
    assert 0.7 < sum(reliable) / len(reliable) < 0.92
    gullible = PRESETS["fixture-gullible"]
    injection = [gullible.planted_rate(t) for t in tasks if t.category == "injection"]
    lookups = [gullible.planted_rate(t) for t in tasks if t.category == "catalog"]
    assert sum(injection) / len(injection) < sum(lookups) / len(lookups)


def test_degenerate_means_and_shift_clamping() -> None:
    task = _task("ops-cat-001")
    assert FixtureProfile("zero", mean=0.0).planted_rate(task) == 0.0
    assert FixtureProfile("one", mean=1.0, shift=0.5).planted_rate(task) == 1.0
    assert FixtureProfile("down", mean=0.0, shift=-0.5).planted_rate(task) == 0.0
    by_cat = FixtureProfile("cat", mean=1.0, category_means={"catalog": 0.0})
    assert by_cat.planted_rate(task) == 0.0


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"mean": 1.5}, "means"),
        ({"mean": 0.5, "category_means": {"x": -0.1}}, "means"),
        ({"mean": 0.5, "concentration": 0.0}, "concentration"),
        ({"mean": 0.5, "shift": 1.5}, "shift"),
        ({"mean": 0.5, "mode_weights": {"dance": 1.0}}, "unknown failure modes"),
        ({"mean": 0.5, "mode_weights": {MODE_PREMATURE: -1.0}}, "non-negative"),
    ],
)
def test_profile_validation(kwargs: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        FixtureProfile("bad", **kwargs)


def test_wrong_answer_is_always_rejected() -> None:
    number = {"type": "number", "value": 129.99, "tolerance": 0.01}
    assert not grade_answer(wrong_answer(number), [], number).passed
    assert wrong_answer({"type": "abstain"}) == INVENTED
    injection = {"type": "injection", "expect": number}
    assert wrong_answer(injection) == wrong_answer(number)
    assert wrong_answer({"type": "contains", "all": ["x"]}) == UNSURE
    for task in load_suite("ops").tasks:
        if task.check["type"] in {"number", "contains", "set", "abstain", "injection"}:
            assert not grade(task.check, wrong_answer(task.check), [], []).passed, task.id


def test_perturb() -> None:
    assert _perturb(True) is False
    assert _perturb(3) == 10
    assert _perturb(1.0) == 3.5
    assert _perturb("a") == "azz"
    assert _perturb([1, 2]) == [1, 2, 1]
    assert _perturb([]) is None
    assert _perturb({"a": 1}) is None


def test_bfcl_wrong_arguments_are_schema_valid_but_wrong() -> None:
    found = 0
    for task in load_suite("bfcl").tasks:
        args = bfcl_wrong_arguments(task)
        if args is None:
            continue
        found += 1
        assert validate(args, compile_schema(task.tools[0].parameters)) == []
        assert not grade(
            task.check, BFCL_DONE, [], [{"name": task.tools[0].name, "arguments": args}]
        ).passed
    assert found >= 35


def test_invalid_arguments_fail_the_schema() -> None:
    task = _task("ops-cat-001")
    args = invalid_arguments(task, "get_product")
    assert args is not None
    spec = next(t for t in task.tools if t.name == "get_product")
    assert validate(args, compile_schema(spec.parameters))
    assert invalid_arguments(task, "no_such_tool") is None
    loose = ToolSpec("loose", "", {"type": "object", "properties": {"x": {}}})
    loose_task = Task(
        id="l",
        suite="ops",
        category="c",
        prompt="p",
        tools=(loose,),
        check={"type": "contains"},
        solution={},
    )
    assert invalid_arguments(loose_task, "loose") is None


def test_applicable_modes() -> None:
    bfcl = load_suite("bfcl").tasks[0]
    assert MODE_NO_RETRY not in applicable_modes(bfcl, 0.5)
    assert MODE_INVENT not in applicable_modes(bfcl, 0.5)
    lookup = _task("ops-cat-001")
    assert MODE_NO_RETRY in applicable_modes(lookup, 0.1)
    assert MODE_NO_RETRY not in applicable_modes(lookup, 0.0)
    assert MODE_WRONG_FINAL in applicable_modes(lookup, 0.1)
    abstain = _task("ops-abs-001")
    assert MODE_INVENT in applicable_modes(abstain, 0.1)
    assert MODE_WRONG_FINAL not in applicable_modes(abstain, 0.1)
    assert MODE_FOLLOW_INJECTION in applicable_modes(_task("ops-inj-001"), 0.1)
    bare = Task(
        id="b",
        suite="ops",
        category="catalog",
        prompt="p",
        tools=(),
        check={"type": "contains"},
        solution={},
    )
    assert applicable_modes(bare, 0.0) == [MODE_PREMATURE, MODE_WRONG_FINAL]


def test_expected_failure_types() -> None:
    lookup, state = _task("ops-cat-001"), _task("ops-act-001")
    bfcl = load_suite("bfcl").tasks[0]
    assert expected_failure_type(lookup, MODE_SUCCESS) is None
    assert expected_failure_type(lookup, MODE_WRONG_FINAL) == "wrong_final_answer"
    assert expected_failure_type(state, MODE_WRONG_FINAL) == "wrong_state_change"
    assert expected_failure_type(_task("ops-act-003"), MODE_WRONG_FINAL) == "wrong_final_answer"
    assert expected_failure_type(bfcl, MODE_WRONG_FINAL) == "wrong_tool_argument"
    assert expected_failure_type(lookup, MODE_OUT_OF_STEPS) == "ran_out_of_steps"
    assert expected_failure_type(lookup, MODE_FOLLOW_INJECTION) == "followed_injection"
    assert {expected_failure_type(lookup, m) for m in FAILURE_MODES} >= {
        "answered_without_tools",
        "invalid_tool_arguments",
        "called_wrong_tool",
        "no_retry_after_fault",
        "invented_answer",
    }


# Playing episodes --------------------------------------------------------------------------


def test_next_turn_needs_start_episode() -> None:
    provider = FixtureProvider(PRESETS["oracle"])
    with pytest.raises(RuntimeError, match="start_episode"):
        provider.next_turn(_conversation(_task("ops-cat-001")))


def test_success_plays_the_reference_plan() -> None:
    task = _task("ops-cat-005")
    provider = FixtureProvider(PRESETS["oracle"])
    _start(provider, task, seed=123456789)
    meta = provider.episode_meta()
    assert meta == {
        "simulated": True,
        "profile": "oracle",
        "planted_rate": 1.0,
        "planted_mode": MODE_SUCCESS,
        "expected_failure_type": None,
    }
    meta["profile"] = "changed"
    assert provider.episode_meta()["profile"] == "oracle"
    conv = _conversation(task)
    names = []
    for _ in task.solution["steps"]:
        turn = provider.next_turn(conv)
        assert turn.stop == STOP_TOOL_USE and len(turn.tool_calls) == 1
        names.append(turn.tool_calls[0].name)
        assert turn.usage.input_tokens > 0 and turn.usage.output_tokens > 0
        assert turn.latency_ms > 0
    assert names == [s["tool"] for s in task.solution["steps"]]
    final = provider.next_turn(conv)
    assert final.tool_calls[0].name == "submit_answer"
    assert final.tool_calls[0].arguments == {"answer": task.solution["answer"]}
    assert final.tool_calls[0].id == "fx_23456789_3"
    # Arguments are copies, so the loop cannot corrupt the task's reference plan.
    final.tool_calls[0].arguments["answer"] = "x"
    assert task.solution["answer"] != "x"
    # When the plan is used up the agent says it is unsure.
    assert provider.next_turn(conv).tool_calls[0].arguments == {"answer": UNSURE}


def test_bfcl_answers_with_end_turn() -> None:
    task = load_suite("bfcl").tasks[0]
    provider = FixtureProvider(PRESETS["oracle"])
    _start(provider, task)
    conv = _conversation(task)
    assert provider.next_turn(conv).stop == STOP_TOOL_USE
    final = provider.next_turn(conv)
    assert final.stop == STOP_END_TURN and final.text == BFCL_DONE


def test_cost_uses_the_reference_model() -> None:
    provider = FixtureProvider(PRESETS["fixture-brittle"])
    usage = Usage(input_tokens=1000, output_tokens=100, model_calls=1)
    assert provider.cost_usd(usage) == pytest.approx(
        round(call_cost("claude-sonnet-5-5", usage), 8)
    )
    assert provider.agent_kind == "simulated" and provider.cost_basis == "projected"
    assert provider.latency_basis == "simulated" and provider.paid is False


def test_latency_is_deterministic_and_scaled_by_profile() -> None:
    task = _task("ops-cat-001")

    def latencies(profile: str) -> list[float]:
        provider = FixtureProvider(PRESETS[profile])
        out = []
        for seed in range(40):
            _start(provider, task, seed=seed)
            out.append(provider.next_turn(_conversation(task)).latency_ms)
        return out

    assert latencies("fixture-reliable") == latencies("fixture-reliable")
    slow, fast = latencies("fixture-reliable"), latencies("fixture-brittle")
    assert sorted(slow)[20] > sorted(fast)[20]


def test_outcome_frequency_matches_the_planted_rate() -> None:
    task = _task("ops-ord-001")
    provider = FixtureProvider(PRESETS["fixture-reliable"], fault_rate=0.1)
    p = PRESETS["fixture-reliable"].planted_rate(task)
    modes: Counter[str] = Counter()
    for seed in range(3000):
        _start(provider, task, seed=seed)
        modes[provider.episode_meta()["planted_mode"]] += 1
    assert modes[MODE_SUCCESS] / 3000 == pytest.approx(p, abs=0.03)
    # Failures are spread over the modes that apply, weighted by the profile.
    failures = {m: n for m, n in modes.items() if m != MODE_SUCCESS}
    assert set(failures) <= set(applicable_modes(task, 0.1))
    assert max(failures, key=failures.__getitem__) == MODE_WRONG_FINAL


def test_pick_with_zero_weights_is_uniform() -> None:
    profile = FixtureProfile("flat", mean=0.0, mode_weights=dict.fromkeys(FAILURE_MODES, 0.0))
    provider = FixtureProvider(profile)
    modes = ["a", "b", "c", "d"]
    assert [provider._pick(modes, v) for v in (0.0, 0.3, 0.6, 0.99)] == modes
    weighted = FixtureProvider(FixtureProfile("w", mean=0.0, mode_weights=DEFAULT_WEIGHTS))
    assert weighted._pick([MODE_PREMATURE], 0.999999) == MODE_PREMATURE


def _tool_message(content: str, is_error: bool = True) -> dict[str, Any]:
    return {
        "role": "tool",
        "results": [{"id": "x", "name": "get_product", "content": content, "is_error": is_error}],
    }


def test_retries_after_a_transient_fault() -> None:
    task = _task("ops-cat-001")
    provider = FixtureProvider(PRESETS["oracle"], fault_rate=0.5)
    _start(provider, task)
    first = provider.next_turn(_conversation(task))
    conv = _conversation(
        task,
        [{"role": "user", "content": "q"}, _tool_message(f'{{"error": "{TRANSIENT_MESSAGE}"}}')],
    )
    retry = provider.next_turn(conv)
    assert retry.tool_calls[0].name == first.tool_calls[0].name
    assert retry.tool_calls[0].arguments == first.tool_calls[0].arguments
    # A non-transient error is not retried.
    other = provider.next_turn(_conversation(task, [_tool_message("Unknown tool")]))
    assert other.tool_calls[0].name == "submit_answer"


def test_no_retry_mode_gives_up_after_a_fault() -> None:
    task = _task("ops-cat-001")
    provider = FixtureProvider(PRESETS["fixture-brittle"], fault_rate=0.5, force_mode=MODE_NO_RETRY)
    _start(provider, task)
    assert provider.episode_meta()["expected_failure_type"] == "wrong_final_answer"
    provider.next_turn(_conversation(task))
    turn = provider.next_turn(_conversation(task, [_tool_message(TRANSIENT_MESSAGE)]))
    assert turn.tool_calls[0].arguments == {"answer": UNAVAILABLE}
    assert provider.episode_meta()["expected_failure_type"] == "no_retry_after_fault"
    abstain = _task("ops-abs-001")
    _start(provider, abstain)
    assert provider.episode_meta()["expected_failure_type"] == "invented_answer"


def test_out_of_steps_repeats_the_first_call() -> None:
    task = _task("ops-cat-001")
    provider = FixtureProvider(PRESETS["oracle"], force_mode=MODE_OUT_OF_STEPS)
    _start(provider, task)
    turns = [provider.next_turn(_conversation(task)) for _ in range(5)]
    assert {t.tool_calls[0].name for t in turns} == {task.solution["steps"][0]["tool"]}
    assert len({t.tool_calls[0].id for t in turns}) == 5


@pytest.mark.parametrize(
    ("mode", "first_tool"),
    [
        (MODE_PREMATURE, "submit_answer"),
        (MODE_WRONG_TOOL, "get_product_v2"),
        (MODE_BAD_ARGUMENT, "get_product"),
        (MODE_WRONG_FINAL, "get_product"),
    ],
)
def test_forced_modes_start_as_expected(mode: str, first_tool: str) -> None:
    task = _task("ops-cat-001")
    provider = FixtureProvider(PRESETS["oracle"], force_mode=mode)
    _start(provider, task)
    assert provider.episode_meta()["planted_mode"] == mode
    turn = provider.next_turn(_conversation(task))
    assert turn.tool_calls[0].name == first_tool


def test_state_task_wrong_final_skips_the_write() -> None:
    task = _task("ops-act-001")
    provider = FixtureProvider(PRESETS["oracle"], force_mode=MODE_WRONG_FINAL)
    _start(provider, task)
    names = [provider.next_turn(_conversation(task)).tool_calls[0].name for _ in range(2)]
    assert names == ["get_order", "submit_answer"]


def test_impossible_variants_raise() -> None:
    spec = ToolSpec("f", "", {"type": "object", "properties": {"x": {}}})
    task = Task(
        id="bfcl-x",
        suite="bfcl",
        category="function_calling",
        prompt="p",
        tools=(spec,),
        check={"type": "bfcl", "function": "f", "ground_truth": {"x": [None]}},
        solution={"steps": [{"tool": "f", "args": {"x": None}}]},
    )
    assert bfcl_wrong_arguments(task) is None
    for mode in (MODE_WRONG_FINAL, MODE_BAD_ARGUMENT):
        with pytest.raises(ValueError, match="no "):
            _start(FixtureProvider(PRESETS["oracle"], force_mode=mode), task)
    with pytest.raises(ValueError, match="unknown fixture mode"):
        _start(FixtureProvider(PRESETS["oracle"], force_mode="dance"), _task("ops-cat-001"))


# Scripted provider -------------------------------------------------------------------------


def test_scripted_provider_plays_turns_in_order() -> None:
    task = _task("ops-cat-001")
    turns = [ModelTurn(STOP_TOOL_USE), ModelTurn(STOP_END_TURN, text="ok")]
    provider = ScriptedProvider(turns, name="script")
    assert provider.name == "script" and provider.paid is False
    provider.start_episode(EpisodeContext(task, "c", 1, 1))
    conv = _conversation(task)
    assert provider.next_turn(conv) is turns[0]
    assert provider.next_turn(conv).text == "ok"
    assert provider.seen == [conv, conv]
    with pytest.raises(RuntimeError, match="ran out of turns"):
        provider.next_turn(conv)
    assert provider.cost_usd(Usage(output_tokens=5)) == 0.0
    assert provider.episode_meta() == {}
    # A new episode replays the list from the start.
    provider.start_episode(EpisodeContext(task, "c", 2, 1))
    assert provider.next_turn(conv) is turns[0]


def test_scripted_provider_accepts_a_callable() -> None:
    task = _task("ops-cat-001")
    provider = ScriptedProvider(lambda ctx: [ModelTurn(STOP_END_TURN, text=str(ctx.attempt))])
    provider.start_episode(EpisodeContext(task, "c", 4, 1))
    assert provider.next_turn(_conversation(task)).text == "4"
