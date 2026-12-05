"""LLM jobs: each job's default model (Claude; Gemini for audio), env overrides, and Claude's effort / max_tokens shaping (core/llm.py).

Run: bin/test test_llm_jobs
"""

import os
import sys

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("llm_jobs_test")

from core import llm
from core.agent import AgentOrchestrator

results = []


def check(name, condition, detail=""):
    results.append(bool(condition))
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail and not condition else ""))


# Defaults: the agent and search on Sonnet, background jobs on Haiku (transcription: test_transcription.py).
defaults = {job: llm.model(job) for job in llm._CHAINS}
check("defaults: chat and search on Sonnet", defaults["chat"] == defaults["search"] == llm.SONNET, str(defaults))
check("defaults: background jobs on Haiku",
      all(defaults[j] == llm.HAIKU for j in ("calls", "notifications", "briefs", "shopping", "money", "telegram")), str(defaults))
check("defaults: no job is transcription (it has its own order)", "transcribe" not in defaults, str(defaults))

# Env chains still win.
os.environ["BACKGROUND_MODEL"] = "anthropic/claude-sonnet-5-5"
os.environ["CALL_ANALYSIS_MODEL"] = "anthropic/claude-opus-5-5"
os.environ["MODEL"] = "anthropic/claude-opus-5-5"
check("env: a job's own variable first", llm.model("calls") == "anthropic/claude-opus-5-5")
check("env: then BACKGROUND_MODEL", llm.model("briefs") == "anthropic/claude-sonnet-5-5")
check("env: search falls back to MODEL", llm.model("search") == "anthropic/claude-opus-5-5")
for var in ("BACKGROUND_MODEL", "CALL_ANALYSIS_MODEL", "MODEL"):
    del os.environ[var]

# Effort per job and purpose (thinking_kwargs / effort_for).
helper = llm.thinking_kwargs(llm.SONNET, llm.effort_for("task_emoji_x", "chat"), {"temperature": 0.0, "max_tokens": 5})
check("claude: chat helpers think at low effort", helper.get("output_config") == {"effort": "low"}, str(helper))
check("claude: a tiny max_tokens leaves room for thinking", helper["max_tokens"] >= 1024, str(helper))
check("effort: a user-started purpose without one keeps the model's default",
      llm.effort_for("voice_summary") == "" and "output_config" not in llm.thinking_kwargs(llm.HAIKU, "", {}))
check("effort: search thinks at medium", llm.effort_for("chat", "search") == "medium"
      and llm.thinking_kwargs(llm.SONNET, "medium", {}).get("output_config") == {"effort": "medium"})
check("effort: background purposes think at low", llm.effort_for("wake_briefing") == "low"
      and llm.effort_for("weekly_review", "briefs") == "low")
check("effort: chat and search unchanged", llm.effort_for("chat", "chat") == "low" and llm.effort_for("", "search") == "medium")
from core import purposes
purposes.register("test_careful", "fast", "Careful", addon="test_effort", background=True, effort="high")
check("effort: a purpose's own effort wins over background low", llm.effort_for("test_careful") == "high")
os.environ["EFFORT_TEST_CAREFUL"] = "medium"
check("effort: EFFORT_<PURPOSE> in env wins", llm.effort_for("test_careful") == "medium")
del os.environ["EFFORT_TEST_CAREFUL"]
try:
    purposes.register("test_bad", "fast", addon="test_effort", effort="extreme")
    check("effort: an unknown effort is refused", False)
except ValueError:
    check("effort: an unknown effort is refused", True)
purposes.forget_addon("test_effort")
mine = llm.thinking_kwargs(llm.SONNET, "low", {"output_config": {"effort": "high"}})
check("claude: the caller's effort wins", mine["output_config"] == {"effort": "high"}, str(mine))
check("claude: reasoning_effort is left to LiteLLM",
      "output_config" not in llm.thinking_kwargs(llm.SONNET, "low", {"reasoning_effort": "high"}))
plain = {"temperature": 0.0, "max_tokens": 5}
check("gemini / ollama: kwargs untouched", llm.thinking_kwargs("gemini/gemini-3.1-flash-lite", "low", plain) == plain
      and llm.thinking_kwargs("ollama/llama3.2", "low", plain) == plain)
o = llm.thinking_kwargs("openai/o4-mini", "low", plain)
check("openai reasoning models: reasoning_effort", o.get("reasoning_effort") == "low" and o["max_tokens"] == 5, str(o))
check("openai non-reasoning models: untouched", llm.thinking_kwargs("openai/gpt-4o", "low", plain) == plain)

# Telegram / trigger runs (the server profile) think at medium on Claude.
server = AgentOrchestrator(model=llm.SONNET)._profile(None).completion_kwargs()
check("server profile: Claude at medium effort", server.get("output_config") == {"effort": "medium"}, str(server))
gemini = AgentOrchestrator(model="gemini/server-default")._profile(None).completion_kwargs()
check("server profile: other providers unchanged", gemini == {"model": "gemini/server-default"}, str(gemini))

# Cache breakpoint on the tool list for Claude only.
tools = [{"type": "function", "function": {"name": "a"}}, {"type": "function", "function": {"name": "b"}}]
marked = llm.cacheable_tools(tools, llm.HAIKU)
check("cache: Claude's last tool is a breakpoint", marked[-1].get("cache_control") == {"type": "ephemeral"} and "cache_control" not in marked[0])
check("cache: other providers untouched", llm.cacheable_tools(tools, "gemini/x") is tools)
three = [*tools, {"type": "function", "function": {"name": "c"}}]
mid = llm.cacheable_tools(three, llm.HAIKU, prefix=2)
check("cache: the breakpoint closes the stable prefix (loaded tools after it)",
      [("cache_control" in t) for t in mid] == [False, True, False] and len(mid) == 3)
check("cache: an empty prefix marks nothing", llm.cacheable_tools(three, llm.HAIKU, prefix=0) is three)

passed = sum(results)
print(f"\n{passed}/{len(results)} checks passed")
sys.exit(0 if passed == len(results) else 1)
