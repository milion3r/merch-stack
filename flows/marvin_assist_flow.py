#!/usr/bin/env python3
"""
Marvin Assist Flow (Prefect 3)
- Etapy control_flow: Validate → Analyze (Marvin) → Decide → Act → Persist
- Uruchamiany w workerze Prefecta (Python/Bash przez docker exec) lub via Prefect API deployment
- Persistencja wyników do Hasury (opcjonalnie, gdy zmienne środowiskowe są ustawione)

Wymagania:
- Prefect 3
- marvin==2.3.1
- controlflow==0.9.0 (opcjonalnie użyty konceptualnie; etapy odwzorowane jako Prefect tasks)
- httpx, requests

Uruchomienie lokalne w workerze (CLI):
python -m flows.marvin_assist_flow --prompt "..." --context "..." --persist true

Integracja przez Prefect API:
- Zarejestrować deployment dla tej funkcji/flow i wywoływać poprzez PREFECT_API_URL
"""

import os
import json
import time
import argparse
from typing import Optional, Dict, Any

import httpx
from prefect import flow, task, get_run_logger
from prefect.states import State

# Marvin: AI functions
try:
    from marvin import ai_fn
except Exception as e:
    ai_fn = None  # fallback, logujemy brak biblioteki w Validate


# =========================
# Etapy – Prefect Tasks
# =========================

@task(name="Validate")
def validate_inputs(prompt: str, context: Optional[str], persist: bool) -> Dict[str, Any]:
    """
    Walidacja i przygotowanie środowiska wykonania.
    """
    logger = get_run_logger()
    errors = []

    if not prompt or not prompt.strip():
        errors.append("prompt is required and cannot be empty")

    # Sprawdzenie obecności Marvin
    marvin_available = ai_fn is not None
    if not marvin_available:
        errors.append("marvin library not available (import marvin failed)")

    # Walidacja Hasura persistencji (opcjonalne)
    hasura_endpoint = os.getenv("HASURA_GRAPHQL_ENDPOINT", "").strip()
    hasura_admin_secret = os.getenv("HASURA_ADMIN_SECRET", "").strip()
    can_persist = bool(hasura_endpoint and hasura_admin_secret and persist)

    logger.info(f"[Validate] persist={persist}, can_persist={can_persist}")
    logger.info(f"[Validate] Marvin available={marvin_available}")
    # Environment diagnostics (no secrets logged)
    in_container = bool(os.path.exists("/.dockerenv") or os.getenv("DOCKER_CONTAINER"))
    env_snapshot = {
        "in_container": in_container,
        "HASURA_GRAPHQL_ENDPOINT": hasura_endpoint,
        "MARVIN_OPENAI_API_BASE": os.getenv("MARVIN_OPENAI_API_BASE", ""),
        "MARVIN_OPENAI_MODEL": os.getenv("MARVIN_OPENAI_MODEL", ""),
        "OPENAI_BASE_URL": os.getenv("OPENAI_BASE_URL", ""),
        "OPENAI_API_KEY_present": bool(os.getenv("OPENAI_API_KEY", "").strip()),
        "MARVIN_OPENAI_API_KEY_present": bool(os.getenv("MARVIN_OPENAI_API_KEY", "").strip()),
        "OPENROUTER_API_KEY_present": bool(os.getenv("OPENROUTER_API_KEY", "").strip()),
    }
    logger.info(f"[Validate] Env snapshot: {json.dumps(env_snapshot)}")
    if errors:
        logger.error(f"[Validate] Errors: {errors}")

    return {
        "errors": errors,
        "marvin_available": marvin_available,
        "can_persist": can_persist,
        "hasura": {
            "endpoint": hasura_endpoint,
            "admin_secret": hasura_admin_secret,
        },
        "context": (context or "").strip(),
        "prompt": prompt.strip(),
    }


# Definicja AI funkcji Marvin (gdy dostępna)
if ai_fn is not None:
    @ai_fn
    def marvin_analyze(prompt: str, context: str) -> str:
        """
        Analyze the given prompt within the provided context and return
        a concise, technically actionable response (PL language preferred).
        """
        return "placeholder - marvin will replace this return with AI-generated content"
else:
    # Fallback dummy analyzer
    def marvin_analyze(prompt: str, context: str) -> str:
        return f"(fallback analyzer)\nPrompt: {prompt}\nContext: {context}\nResult: Marvin not available."


@task(name="Analyze (Marvin)")
def analyze_with_marvin(validated: Dict[str, Any]) -> Dict[str, Any]:
    """
    Wykonuje analizę przez Marvin (lub fallback).
    """
    logger = get_run_logger()
    if validated["errors"]:
        logger.warning("[Analyze] Skipping due to validation errors.")
        return {
            "analysis": "",
            "ok": False,
            "reason": "validation errors",
            "errors": validated["errors"],
        }

    prompt = validated["prompt"]
    context = validated["context"]
    start = time.time()
    # Env snapshot for Marvin/OpenAI provider (no secrets logged)
    base_url = os.getenv("MARVIN_OPENAI_API_BASE") or os.getenv("OPENAI_BASE_URL") or ""
    model = os.getenv("MARVIN_OPENAI_MODEL", "")
    openai_key_present = bool(os.getenv("OPENAI_API_KEY", "").strip())
    marvin_key_present = bool(os.getenv("MARVIN_OPENAI_API_KEY", "").strip())
    openrouter_key_present = bool(os.getenv("OPENROUTER_API_KEY", "").strip())
    logger.info(
        f"[Analyze] Env snapshot: base_url={base_url or 'unset'}, "
        f"model={model or 'unset'}, "
        f"keys_present={{'OPENAI': {openai_key_present}, 'MARVIN_OPENAI': {marvin_key_present}, 'OPENROUTER': {openrouter_key_present}}}"
    )
    try:
        result_text = marvin_analyze(prompt, context)
        elapsed = round(time.time() - start, 3)
        logger.info(f"[Analyze] Completed in {elapsed}s, length={len(result_text)}")
        return {
            "analysis": result_text,
            "ok": True,
            "elapsed": elapsed,
        }
    except Exception as e:
        logger.error(f"[Analyze] Marvin error: {e}")
        return {
            "analysis": "",
            "ok": False,
            "reason": "marvin error",
            "error": str(e),
        }


@task(name="Decide")
def decide_next_steps(validated: Dict[str, Any], analysis: Dict[str, Any]) -> Dict[str, Any]:
    """
    Decyzja o dalszych krokach na podstawie wyniku analizy.
    """
    logger = get_run_logger()
    ok = bool(analysis.get("ok"))
    can_persist = bool(validated.get("can_persist"))
    decision = {
        "persist": ok and can_persist,
        "message": "Persist to Hasura" if ok and can_persist else "Skip persist",
        "ok": ok,
    }
    logger.info(f"[Decide] Decision: {decision}")
    return decision


@task(name="Act")
def act_on_decision(decision: Dict[str, Any]) -> Dict[str, Any]:
    """
    Miejsce na dalsze działania po analizie (np. wywołanie flowów/komend).
    Tu pozostawiamy jako no-op lub log.
    """
    logger = get_run_logger()
    logger.info(f"[Act] Action={decision.get('message')}, ok={decision.get('ok')}")
    return {"acted": True, "action_message": decision.get("message")}


@task(name="Persist (Hasura)")
def persist_to_hasura(validated: Dict[str, Any], analysis: Dict[str, Any]) -> Dict[str, Any]:
    """
    Zapisuje wynik do Hasury (przykładowa mutacja).
    Zakładamy istnienie tabeli 'marvin_results' ze schematem minimalnym:
    - id (auto)
    - prompt (text)
    - context (text)
    - result (text)
    - created_at (timestamp)
    """
    logger = get_run_logger()

    endpoint = validated["hasura"]["endpoint"]
    admin_secret = validated["hasura"]["admin_secret"]
    prompt = validated["prompt"]
    context = validated["context"]
    result_text = analysis.get("analysis") or ""

    if not endpoint or not admin_secret:
        logger.warning("[Persist] Hasura config missing; skipping persist.")
        return {"persisted": False, "reason": "missing hasura config"}

    # Przykładowa mutacja GraphQL
    mutation = """
    mutation InsertMarvinResult($prompt: String!, $context: String!, $result: String!) {
      insert_marvin_results_one(object: {
        prompt: $prompt,
        context: $context,
        result: $result
      }) {
        id
        prompt
        context
        result
        created_at
      }
    }
    """
    variables = {"prompt": prompt, "context": context, "result": result_text}

    headers = {
        "Content-Type": "application/json",
        "x-hasura-admin-secret": admin_secret,
    }

    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(endpoint, headers=headers, json={"query": mutation, "variables": variables})
            data = resp.json()
            if resp.status_code != 200:
                logger.error(f"[Persist] Hasura HTTP {resp.status_code}: {data}")
                return {"persisted": False, "status": resp.status_code, "data": data}
            # Sprawdzamy błędy GraphQL
            if "errors" in data:
                logger.error(f"[Persist] Hasura GraphQL errors: {data['errors']}")
                return {"persisted": False, "errors": data["errors"]}
            logger.info(f"[Persist] Inserted: {json.dumps(data.get('data', {}))[:200]}...")
            return {"persisted": True, "data": data.get("data", {})}
    except Exception as e:
        logger.error(f"[Persist] Exception: {e}")
        return {"persisted": False, "error": str(e)}


# =========================
# Prefect Flow
# =========================

@flow(name="marvin-assist-flow")
def marvin_assist_flow(prompt: str, context: Optional[str] = None, persist: bool = False) -> Dict[str, Any]:
    """
    Główny flow uruchamiający etapy control_flow i zwracający podsumowanie.
    """
    v = validate_inputs(prompt, context, persist)
    a = analyze_with_marvin(v)
    d = decide_next_steps(v, a)
    act = act_on_decision(d)

    persist_result = None
    if d.get("persist"):
        persist_result = persist_to_hasura(v, a)

    return {
        "validated": v,
        "analysis": a,
        "decision": d,
        "act": act,
        "persist": persist_result,
    }


# =========================
# CLI Entrypoint
# =========================

def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Marvin Assist Flow")
    parser.add_argument("--prompt", required=True, type=str, help="Prompt to analyze")
    parser.add_argument("--context", required=False, type=str, default="", help="Optional analysis context")
    parser.add_argument("--persist", required=False, type=str, default="false", help="Persist results to Hasura (true/false)")
    return parser.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    persist_flag = str(args.persist).lower() in {"true", "1", "yes", "y"}
    # Uruchomienie flow bezpośrednio z CLI
    result = marvin_assist_flow(prompt=args.prompt, context=args.context, persist=persist_flag)
    # Zapis wyniku na stdout (skrót)
    print(json.dumps({
        "ok": bool(result.get("analysis", {}).get("ok")),
        "decision": result.get("decision"),
        "persist": result.get("persist"),
    }, indent=2))