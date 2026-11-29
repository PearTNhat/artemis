#!/usr/bin/env python3
# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""P0 token-level KV-cache probe for Ollama ``/api/chat`` (KE_HOACH_CONTEXT_FLASH).

Replays a multi-turn recorded trace (with tool calls and screenshots) in exact
turn order under both ``scrub`` and ``frozen`` history modes against Ollama's
native ``/api/chat`` endpoint, reading ``prompt_eval_count`` and
``prompt_eval_duration`` per turn alongside the message-level
``PrefixStabilityTracker`` to verify whether Ollama's chat template actually
reuses prefix KV cache across turns.
"""

from __future__ import annotations

import argparse
import base64
import copy
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any, Callable
import urllib.request

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage

from artemis.agents.flash.history_context import (
    PrefixStabilityTracker,
    build_frozen_history_observation,
    estimate_message_tokens,
    extract_screen_identity,
)
from artemis.memory.transcript import TranscriptLedger


@dataclass
class ProbeTurnResult:
    """Single-turn measurement combining message stability and token eval."""

    turn: int
    mode: str
    msg_count: int
    prefix_stable: str
    prefix_status: str
    prompt_eval_count: int
    prompt_eval_ms: float
    eval_count: int
    total_ms: float
    est_tokens: int


def langchain_messages_to_ollama_chat(messages: list[BaseMessage]) -> list[dict[str, Any]]:
    """Converts LangChain messages (with multimodal images) into Ollama ``/api/chat`` format."""
    out: list[dict[str, Any]] = []
    for msg in messages:
        role_raw = getattr(msg, "type", "user")
        role = {"human": "user", "ai": "assistant", "AIMessageChunk": "assistant", "system": "system", "tool": "tool"}.get(
            role_raw, "user"
        )
        content = getattr(msg, "content", "")
        text_parts: list[str] = []
        images: list[str] = []
        if isinstance(content, str):
            text_parts.append(content)
        elif isinstance(content, list):
            for block in content:
                if not isinstance(block, dict):
                    text_parts.append(str(block))
                    continue
                btype = block.get("type")
                if btype == "text":
                    text_parts.append(str(block.get("text", "")))
                elif btype == "image_url" or "image_url" in block:
                    img = block.get("image_url")
                    url = img.get("url", "") if isinstance(img, dict) else str(img or "")
                    if "base64," in url:
                        images.append(url.split("base64,", 1)[1])
                elif btype == "image":
                    b64 = block.get("base64") or block.get("data") or ""
                    if b64:
                        images.append(str(b64))

        entry: dict[str, Any] = {"role": role, "content": "\n".join(p for p in text_parts if p)}
        if images:
            entry["images"] = images
        if role == "assistant":
            tool_calls = getattr(msg, "tool_calls", None) or []
            if tool_calls:
                entry["tool_calls"] = [
                    {
                        "type": "function",
                        "function": {
                            "name": tc.get("name", ""),
                            "arguments": tc.get("args", {}),
                        },
                    }
                    for tc in tool_calls
                ]
        if role == "tool" and getattr(msg, "name", None):
            entry["tool_name"] = msg.name
        out.append(entry)
    return out


def default_ollama_post(base_url: str, payload: dict[str, Any], timeout: float = 120.0) -> dict[str, Any]:
    url = base_url.rstrip("/") + "/api/chat"
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def load_recorded_steps(trace_dir: Path) -> list[dict[str, Any]]:
    """Loads sequential step records + optional JPEG bytes from a trace directory."""
    # Prefer chunked replay directory when present, else <trace_dir>/steps/
    parent = trace_dir.parent
    sid = trace_dir.name
    chunked = parent / "replay" / "data" / f"{sid}_chunked"
    steps: list[dict[str, Any]] = []
    if chunked.exists():
        for step_dir in sorted(chunked.glob("step_*")):
            step_json = step_dir / "step.json"
            if not step_json.exists():
                continue
            rec = json.loads(step_json.read_text(encoding="utf-8"))
            pre_jpg = step_dir / "pre.jpg"
            rec["_pre_b64"] = base64.b64encode(pre_jpg.read_bytes()).decode("utf-8") if pre_jpg.exists() else None
            steps.append(rec)
    if not steps and (trace_dir / "steps").exists():
        for step_dir in sorted((trace_dir / "steps").iterdir()):
            step_json = step_dir / "step.json"
            if step_json.exists():
                rec = json.loads(step_json.read_text(encoding="utf-8"))
                steps.append(rec)
        steps.sort(key=lambda r: int(r.get("step_number") or 0))
    return steps


def build_turn_prompts_from_steps(
    steps: list[dict[str, Any]],
    *,
    mode: str,
    system_prompt: str = "You are an autonomous Android device execution agent.",
    image_scrub_depth: int = 3,
    image_scrub_depth_relaxed: int = 6,
) -> list[list[BaseMessage]]:
    """Reconstructs exact per-turn message lists for ``scrub`` vs ``frozen`` replay."""
    is_frozen = mode == "frozen"
    ledger = TranscriptLedger(
        prune_history_xml=not is_frozen,
        image_scrub_depth=image_scrub_depth,
        image_scrub_depth_relaxed=image_scrub_depth_relaxed,
        xml_scrub_depth=1,
        frozen_history=is_frozen,
    )
    ledger.set_static_prefix([SystemMessage(content=system_prompt)])

    prompts: list[list[BaseMessage]] = []
    for idx, step in enumerate(steps, 1):
        step_num = int(step.get("step_number") or idx)
        pre_b64 = step.get("_pre_b64")
        action = step.get("action_taken") or {}
        act_name = str(action.get("action") or "click")
        act_args = dict(action.get("args") or {})
        thought = str(step.get("operator_raw_thinking") or "")
        outcome = str((step.get("last_execution_result") or {}).get("result") or "dispatched")

        tail_blocks: list[dict[str, Any]] = [
            {"type": "text", "text": f"# CURRENT OBSERVATION [T+{step_num * 5:02d}:00]"},
        ]
        if pre_b64:
            tail_blocks.append({"type": "text", "text": "--- Current Screenshot ---"})
            tail_blocks.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{pre_b64}"}})
        tail_blocks.append({"type": "text", "text": f"--- Visible UI Elements ---\n[1] \"{act_args.get('target_description', 'Target')}\""})
        tail = HumanMessage(content=tail_blocks)

        prompt_msgs = ledger.render([tail])
        # Deep-copy each rendered prompt so later in-place scrubs during subsequent
        # render() calls do not retroactively mutate earlier turn snapshots.
        prompts.append(copy.deepcopy(prompt_msgs))

        tc_id = f"call_{step_num}"
        ai_msg = AIMessage(
            content=thought,
            tool_calls=[{"name": act_name, "args": act_args, "id": tc_id, "type": "tool_call"}],
        )
        tool_msg = ToolMessage(tool_call_id=tc_id, name=act_name, content=outcome)

        if is_frozen:
            title, pkg = extract_screen_identity(None, [])
            hist_obs = build_frozen_history_observation(
                step_num, f"T+{step_num * 5:02d}:00", title, pkg
            )
            ledger.stage_turn([tail, ai_msg, tool_msg], history_observation=hist_obs)
        else:
            ledger.stage_turn([tail, ai_msg, tool_msg])
        ledger.commit_staged(step_key=str(step.get("step_id") or step_num))

    return prompts


def run_probe(
    prompts: list[list[BaseMessage]],
    *,
    mode: str,
    model: str,
    base_url: str,
    tools: list[dict[str, Any]] | None = None,
    num_ctx: int = 32768,
    post_fn: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
) -> list[ProbeTurnResult]:
    """Replays each turn's prompt sequentially against Ollama ``/api/chat``."""
    caller = post_fn or (lambda url, body: default_ollama_post(url, body))
    tracker = PrefixStabilityTracker()
    results: list[ProbeTurnResult] = []
    tool_schemas = tools if tools is not None else [
        {
            "type": "function",
            "function": {
                "name": "click",
                "description": "Click an element",
                "parameters": {"type": "object", "properties": {"target": {"type": "integer"}}},
            },
        }
    ]

    for turn_idx, msgs in enumerate(prompts, 1):
        # Check S + H (all messages preceding the live ephemeral Tail) so prefix
        # stability matches FlashRunner's KV-cache reuse boundary.
        prefix_slice = msgs[:-1] if len(msgs) > 1 else msgs
        pcheck = tracker.check(prefix_slice)
        payload = {
            "model": model,
            "messages": langchain_messages_to_ollama_chat(msgs),
            "tools": tool_schemas,
            "stream": False,
            "options": {"num_ctx": num_ctx, "temperature": 0},
        }
        resp = caller(base_url, payload)
        results.append(
            ProbeTurnResult(
                turn=turn_idx,
                mode=mode,
                msg_count=len(msgs),
                prefix_stable=pcheck.ratio_label,
                prefix_status=pcheck.status,
                prompt_eval_count=int(resp.get("prompt_eval_count") or 0),
                prompt_eval_ms=round(float(resp.get("prompt_eval_duration") or 0) / 1e6, 1),
                eval_count=int(resp.get("eval_count") or 0),
                total_ms=round(float(resp.get("total_duration") or 0) / 1e6, 1),
                est_tokens=estimate_message_tokens(msgs),
            )
        )
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Probe Ollama KV prefix cache across recorded trace turns.")
    parser.add_argument("--trace-dir", required=True, type=Path, help="Path to traces/<session_id>")
    parser.add_argument("--model", default="qwen3-vl:8b-32k", help="Ollama model tag")
    parser.add_argument("--base-url", default="http://127.0.0.1:11435", help="Ollama server base URL")
    parser.add_argument("--max-turns", type=int, default=12, help="Maximum recorded steps to replay")
    parser.add_argument("--num-ctx", type=int, default=32768, help="Ollama num_ctx option")
    args = parser.parse_args()

    steps = load_recorded_steps(args.trace_dir)[: args.max_turns]
    if not steps:
        raise SystemExit(f"No recorded steps found under {args.trace_dir}")

    for mode in ("scrub", "frozen"):
        prompts = build_turn_prompts_from_steps(steps, mode=mode)
        rows = run_probe(prompts, mode=mode, model=args.model, base_url=args.base_url, num_ctx=args.num_ctx)
        print(f"\n=== Mode: {mode} ({len(rows)} turns) ===")
        print("turn | msgs | prefix_stable | status        | prompt_eval_tok | eval_ms | total_ms")
        for r in rows:
            print(
                f"{r.turn:4d} | {r.msg_count:4d} | {r.prefix_stable:13s} | {r.prefix_status:13s} | "
                f"{r.prompt_eval_count:15d} | {r.prompt_eval_ms:7.1f} | {r.total_ms:8.1f}"
            )


if __name__ == "__main__":
    main()
