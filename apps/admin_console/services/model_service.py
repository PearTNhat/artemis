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

import json
import logging
import re
import time
from typing import Any

logger = logging.getLogger(__name__)

_GOOGLE_ERR_MODEL_RE = re.compile(r"Error calling model\s+['\"]([^'\"]+)['\"]", re.IGNORECASE)


class ModelService:
    """Service handling agent architecture profile detection and metadata formatting."""

    # parse_llm_config re-reads and re-validates the config file on every call;
    # /api/sessions calls this once per session row, so cache (provider, model_id)
    # for a short TTL. Config edits take effect within _LLM_INFO_TTL seconds.
    _LLM_INFO_TTL = 10.0
    _llm_info_cache: tuple[float, str, str] | None = None

    @classmethod
    def _get_llm_provider_and_model(cls) -> tuple[str, str]:
        cached = cls._llm_info_cache
        now = time.monotonic()
        if cached and now - cached[0] < cls._LLM_INFO_TTL:
            return cached[1], cached[2]
        provider = "google"
        model_id = "gemini-3.7-flash"
        try:
            from artemis.config import parse_llm_config

            llm_cfg = parse_llm_config()
            if llm_cfg and llm_cfg.operator:
                provider = str(llm_cfg.operator.provider)
                model_id = str(llm_cfg.operator.model)
            elif llm_cfg and llm_cfg.default:
                provider = str(llm_cfg.default.provider)
                model_id = str(llm_cfg.default.model)
        except Exception as exc:
            # Unreadable/invalid LLM config: fall back to display defaults
            # (cached for the TTL, so this logs at most once per window).
            logger.warning("Could not resolve LLM config for display: %s", exc)
        cls._llm_info_cache = (now, provider, model_id)
        return provider, model_id

    @classmethod
    def get_active_model_info(
        cls,
        profile: str | None = None,
        *,
        model_id: str | None = None,
        provider: str | None = None,
    ) -> dict[str, str]:
        """Return active architecture and underlying LLM model configuration."""
        # 1. Determine underlying LLM model and provider (explicit override or active config)
        if model_id is not None or provider is not None:
            resolved_provider = str(provider or "").strip()
            resolved_model_id = str(model_id or "").strip()
        else:
            resolved_provider, resolved_model_id = cls._get_llm_provider_and_model()

        # 2. Determine agent architecture name (Flash vs Pro)
        arch_name = "Flash"
        if profile:
            p_lower = str(profile).lower()
            if "pro" in p_lower:
                arch_name = "Pro"
            elif "flash" in p_lower:
                arch_name = "Flash"
            else:
                arch_name = str(profile).capitalize()

        return {
            "name": arch_name,
            "id": resolved_model_id,
            "provider": resolved_provider,
            "architecture": f"ARTEMIS {arch_name}",
        }

    @staticmethod
    def parse_llm_source(source: str | None) -> tuple[str | None, str | None]:
        """Parse a token-meter ``source`` string into ``(provider, model_id)``."""
        raw = str(source or "").strip()
        if not raw:
            return None, None
        # Strip "lens:<stage>:" prefix if falling back to a lens call
        if raw.startswith("lens:"):
            parts = raw.split(":", 2)
            raw = parts[2].strip() if len(parts) == 3 else ""
            if not raw:
                return None, None
        if ":" in raw:
            prov, model = raw.split(":", 1)
            prov_norm = prov.strip().lower().replace("-", "_")
            if prov_norm in ("agy_oneshot", "gemini_cli"):
                prov_norm = "agy"
            model_clean = model.strip()
            return (prov_norm or None), (model_clean or None)
        # Bare model name without provider prefix
        low = raw.lower()
        if "gemini" in low:
            return "google", raw
        return None, raw

    @staticmethod
    def extract_model_from_fallback_trace(
        trace_name: str | None, payload: Any
    ) -> tuple[str | None, str | None]:
        """Extract ``(provider, model_id)`` from non-``llm_usage`` LLM traces."""
        name_low = str(trace_name or "").strip().lower()
        obj: dict[str, Any] | None = None
        if isinstance(payload, dict):
            obj = payload
        elif isinstance(payload, str) and payload.strip():
            try:
                parsed = json.loads(payload)
                if isinstance(parsed, dict):
                    obj = parsed
            except (ValueError, TypeError):
                obj = None

        provider: str | None = None
        model_id: str | None = None
        if obj:
            raw_prov = obj.get("provider")
            if raw_prov:
                provider = str(raw_prov).strip().lower()
            raw_model = obj.get("model") or obj.get("model_id") or obj.get("model_name")
            if raw_model:
                model_id = str(raw_model).strip()
            err_text = str(obj.get("error") or "")
            if err_text and not model_id:
                m = _GOOGLE_ERR_MODEL_RE.search(err_text)
                if m:
                    model_id = m.group(1).strip()

        if not provider:
            if name_low in ("agychatmodel", "agyoneshotchatmodel"):
                provider = "agy"
            elif name_low == "chatopenai":
                provider = "openai"
            elif name_low == "chatgooglegenerativeai":
                provider = "google"

        return provider, model_id

    @classmethod
    def resolve_session_model(
        cls,
        row_dict: dict[str, Any],
        llm_model_entry: tuple[str | None, str | None] | None = None,
        running_connection: dict[str, Any] | None = None,
    ) -> tuple[str | None, str | None]:
        """Resolve the actual ``(provider, model_id)`` used by a session."""
        provider: str | None = None
        model_id: str | None = None

        if isinstance(running_connection, dict):
            model_id = str(running_connection.get("model_id") or "").strip() or None
            provider = str(running_connection.get("model_provider") or "").strip() or None

        d_info_raw = row_dict.get("device_info")
        if d_info_raw and (not model_id or not provider):
            try:
                d_info = json.loads(d_info_raw) if isinstance(d_info_raw, str) else d_info_raw
                if isinstance(d_info, dict):
                    if not model_id:
                        model_id = (
                            str(
                                d_info.get("model_id")
                                or d_info.get("llm_model")
                                or ""
                            ).strip()
                            or None
                        )
                    if not provider:
                        provider = (
                            str(
                                d_info.get("model_provider")
                                or d_info.get("llm_provider")
                                or ""
                            ).strip()
                            or None
                        )
            except (ValueError, TypeError):
                pass

        if (
            isinstance(llm_model_entry, (tuple, list))
            and len(llm_model_entry) == 2
            and (not model_id or not provider)
        ):
            tr_prov, tr_model = llm_model_entry
            if not model_id and isinstance(tr_model, str) and tr_model:
                model_id = tr_model
            if not provider and isinstance(tr_prov, str) and tr_prov:
                provider = tr_prov

        return provider, model_id

    @staticmethod
    def resolve_session_profile(
        row_dict: dict[str, Any],
        llm_trace_payloads: list[str] | None = None,
        running_profile: str | None = None,
        agent_names: list[str] | None = None,
    ) -> str | None:
        """Resolve the Artemis agent architecture profile ('flash' or 'pro') for a session."""
        sess_profile = None
        d_info_raw = row_dict.get("device_info")
        if d_info_raw:
            try:
                d_info = json.loads(d_info_raw) if isinstance(d_info_raw, str) else d_info_raw
                if isinstance(d_info, dict):
                    p = d_info.get("profile")
                    if p:
                        p_str = str(p).lower()
                        if "pro" in p_str:
                            return "pro"
                        elif "flash" in p_str:
                            return "flash"
            except (ValueError, TypeError):
                # Malformed device_info JSON: try the other profile sources.
                pass

        if (row_dict.get("status") == "running") and running_profile:
            p_str = str(running_profile).lower()
            if "pro" in p_str:
                return "pro"
            elif "flash" in p_str:
                return "flash"

        # Check Agent/Trace names - the most definitive indicator of architecture
        if agent_names:
            agent_names_lower = [str(a).lower() for a in agent_names]
            if any(
                name in ("planner", "validator", "summarizer", "operator", "checker", "diagnoser")
                for name in agent_names_lower
            ):
                return "pro"
            if any("flashrunner" in name for name in agent_names_lower):
                return "flash"

        # Check LLM traces for agent name
        if llm_trace_payloads:
            for tr_payload in llm_trace_payloads:
                if tr_payload:
                    try:
                        p_obj = (
                            json.loads(tr_payload) if isinstance(tr_payload, str) else tr_payload
                        )
                        if isinstance(p_obj, dict):
                            agent_name = str(p_obj.get("agent") or p_obj.get("name") or "").lower()
                            if "flashrunner" in agent_name:
                                return "flash"
                            if any(
                                x in agent_name
                                for x in ("planner", "validator", "operator", "checker")
                            ):
                                return "pro"
                    except (ValueError, TypeError):
                        # Malformed trace payload JSON: skip this trace.
                        pass

        return None


model_service = ModelService()
