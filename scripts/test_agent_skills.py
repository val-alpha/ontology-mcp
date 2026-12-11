"""Verify the skills teach a real agent the build and ask workflows.

Runs the ontology-mcp tools in-process (the same call surface the e2e test
uses) and lets a tool-calling LLM drive them, with nothing but the skills
in its context. No workflow instructions are given in the prompt: if the
agent follows the build and ask sequences anyway, the skills work.

Requires outbound network and an OpenAI-compatible chat completions API
(Mistral by default). Credentials come from the environment only:

    export AGENT_API_KEY=...            # required, never printed
    export AGENT_MODEL=mistral-medium-latest
    export AGENT_BASE_URL=https://api.mistral.ai/v1

    python scripts/test_agent_skills.py            # both phases
    python scripts/test_agent_skills.py --phase ask

By default the harness builds a disposable demo source and metadata store
in temp directories, so no real database is touched. Point
METADATA_DATABASE_URL and SOURCE_DATABASE_URL at your own stores to test
against them instead. Exit code 0 means every phase passed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "examples"))

MAX_STEPS = int(os.environ.get("AGENT_MAX_STEPS", "30"))
ASK_EXPECTED_REVENUE = "480"


def load_skills() -> str:
    parts = []
    for path in sorted((REPO_ROOT / "skills").glob("*/SKILL.md")):
        parts.append(f"<skill path=\"{path.relative_to(REPO_ROOT)}\">\n{path.read_text()}\n</skill>")
    return "\n\n".join(parts)


SYSTEM_PROMPT = (
    "You are an AI agent connected to ontology-mcp tools. Below are the "
    "skills shipped with the server. They describe the workflows; follow "
    "them. Use the tools to accomplish the user's request; do not ask the "
    "user to run commands or edit files.\n\n" + load_skills()
)

BUILD_PROMPT = (
    "A database is already connected to your tools. Build the ontology for "
    "it as well as you can, then tell me the build status."
)

ASK_PROMPT = (
    "What was the revenue per stock item for customers in Pennsylvania? "
    "Give me the numbers."
)


def chat(base_url: str, key: str, model: str, payload: dict) -> dict:
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        if error.code in (502, 503):
            import time

            time.sleep(3)
            with urllib.request.urlopen(request, timeout=180) as response:
                return json.loads(response.read())
        raise


async def run_agent(server, base_url: str, key: str, model: str, prompt: str) -> tuple[list[tuple[str, str]], str]:
    tools = await server.list_tools()
    api_tools = [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description,
                "parameters": t.parameters,
            },
        }
        for t in tools
    ]
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ]
    calls: list[tuple[str, str]] = []
    transcript: list[dict] = []
    final = ""
    for _ in range(MAX_STEPS):
        payload = {
            "model": model,
            "messages": messages,
            "tools": api_tools,
            "tool_choice": "auto",
            "temperature": 0,
            "max_tokens": int(os.environ.get("AGENT_MAX_TOKENS", "4096")),
        }
        response = chat(base_url, key, model, payload)
        message = response["choices"][0]["message"]
        tool_calls = message.get("tool_calls") or []
        assistant_entry: dict = {"role": "assistant"}
        if message.get("content"):
            assistant_entry["content"] = message["content"]
        if tool_calls:
            assistant_entry["tool_calls"] = tool_calls
        messages.append(assistant_entry)
        if not tool_calls:
            final = message.get("content") or ""
            break
        for call in tool_calls:
            name = call["function"]["name"]
            arguments = json.loads(call["function"]["arguments"] or "{}")
            result = await server.call_tool(name, arguments)
            text = result[0][0].text if isinstance(result, list) else str(result)
            calls.append((name, text))
            transcript.append({"tool": name, "arguments": arguments, "output": text})
            print(f"  agent -> {name}({json.dumps(arguments, ensure_ascii=False)[:120]})")
            print(f"    <- {text.splitlines()[0][:150] if text else '(empty)'}")
            messages.append({
                "role": "tool",
                "tool_call_id": call.get("id"),
                "name": name,
                "content": text,
            })
    return calls, final, transcript


def evaluate_build(calls: list[str]) -> tuple[list[str], list[str]]:
    failures: list[str] = []
    warnings: list[str] = []
    if "connect_database" not in calls:
        failures.append("agent never called connect_database")
    if calls.count("propose_term") < 2:
        failures.append(f"only {calls.count('propose_term')} propose_term call(s); expected at least 2 terms")
    if "build_status" not in calls:
        failures.append("agent never called build_status")
    if "propose_sql_attribute" not in calls:
        warnings.append("no metric SQL proposed")
    if "propose_foreign_key" not in calls and "certify" not in calls:
        warnings.append("no join proposed and nothing certified")
    return failures, warnings


def evaluate_ask(calls: list[str], outputs: list[str], final: str) -> list[str]:
    failures: list[str] = []
    if "check_answerable" not in calls:
        failures.append("agent never called check_answerable before answering")
    if "retrieve" not in calls:
        failures.append("agent never called retrieve")
    if "run_sql" not in calls:
        failures.append("agent never called run_sql")
    elif "retrieve" in calls and calls.index("retrieve") > calls.index("run_sql"):
        failures.append("agent ran SQL before retrieve; the grounding gate should have refused")
    for output in outputs:
        if output.startswith("REJECTED"):
            failures.append(f"a query was rejected: {output.splitlines()[0][:120]}")
    lowered = final.lower()
    if ASK_EXPECTED_REVENUE not in final or "pennsylvania" not in lowered:
        failures.append(
            f"final answer does not contain the expected evidence "
            f"({ASK_EXPECTED_REVENUE} and Pennsylvania); got: {final[:200]!r}"
        )
    return failures


def prepare_env(isolate: bool) -> None:
    if isolate:
        tmp = tempfile.mkdtemp(prefix="ontology-agent-harness-")
        source = tmp + "/source.db"
        sys.path.insert(0, str(REPO_ROOT / "examples"))
        from make_demo_database import build_demo_source

        build_demo_source(Path(source))
        os.environ["METADATA_DATABASE_URL"] = f"sqlite:///{tmp}/metadata.db"
        os.environ["SOURCE_DATABASE_URL"] = f"sqlite:///{source}"
    for variable in ("METADATA_DATABASE_URL", "SOURCE_DATABASE_URL"):
        if not os.environ.get(variable):
            raise SystemExit(f"{variable} is required (or run without --real-db to use the demo database)")


async def main_async(phase: str, isolate: bool, transcript_path: str | None) -> int:
    from ontology_mcp.config import get_settings
    from ontology_mcp.server import create_server

    prepare_env(isolate)
    key = os.environ.get("AGENT_API_KEY")
    if not key:
        raise SystemExit("AGENT_API_KEY is required in the environment (it is never read from anywhere else)")
    base_url = os.environ.get("AGENT_BASE_URL", "https://api.mistral.ai/v1")
    model = os.environ.get("AGENT_MODEL", "mistral-medium-latest")

    get_settings.cache_clear()
    server = create_server()
    passed = True

    if phase in ("both", "build"):
        print("=== build phase (agent drives, empty ontology) ===")
        agent_calls, final, transcript = await run_agent(server, base_url, key, model, BUILD_PROMPT)
        calls = [name for name, _ in agent_calls]
        outputs = [text for _, text in agent_calls]
        failures, warnings = evaluate_build(calls)
        print(f"  agent final: {final[:300]}")
        for problem in failures:
            passed = False
            print(f"  FAIL: {problem}")
        for warning in warnings:
            print(f"  warn: {warning}")
        if not failures:
            print("  build phase PASS")
        if transcript_path:
            Path(transcript_path).write_text(json.dumps(
                {"phase": "build", "prompt": BUILD_PROMPT, "final": final, "calls": transcript}, indent=2,
            ))

    if phase in ("both", "ask"):
        print("=== ask phase (ontology prebuilt deterministically, agent answers) ===")
        get_settings.cache_clear()
        server = create_server()
        await server.call_tool("connect_database", {"name": "default"})
        await server.call_tool("propose_term", {
            "name": "Revenue",
            "description": "Revenue sums the extended price of invoice lines",
            "synonyms": ["sales"],
            "tables": ["main.invoicelines"],
        })
        for table in ["main.invoices", "main.customers", "main.stateprovinces", "main.invoicelines", "main.stockitems"]:
            await server.call_tool("describe_table", {"table": table})
        agent_calls, final, transcript = await run_agent(server, base_url, key, model, ASK_PROMPT)
        calls = [name for name, _ in agent_calls]
        outputs = [text for _, text in agent_calls]
        failures = evaluate_ask(calls, outputs, final)
        print(f"  agent final: {final[:300]}")
        for problem in failures:
            passed = False
            print(f"  FAIL: {problem}")
        if not failures:
            print("  ask phase PASS")
        if transcript_path:
            Path(transcript_path).write_text(json.dumps(
                {"phase": "ask", "prompt": ASK_PROMPT, "final": final, "calls": transcript}, indent=2,
            ))

    print("=== overall: PASS ===" if passed else "=== overall: FAIL ===")
    return 0 if passed else 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--phase", choices=["build", "ask", "both"], default="both")
    parser.add_argument(
        "--real-db",
        action="store_true",
        help="use METADATA_DATABASE_URL and SOURCE_DATABASE_URL from the environment instead of a disposable demo database",
    )
    parser.add_argument(
        "--transcript",
        help="write the full agent input/output transcript as JSON to this path",
    )
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main_async(args.phase, isolate=not args.real_db, transcript_path=args.transcript)))


if __name__ == "__main__":
    main()
