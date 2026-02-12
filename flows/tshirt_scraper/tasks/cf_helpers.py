"""ControlFlow helpers — model init, Pydantic v2 patch, safe wrappers."""
import os
import logging

logger = logging.getLogger(__name__)

_cf_initialized = False


def init_controlflow():
    """Inicjalizuj ControlFlow z prawidłowym modelem + patch Pydantic v2.
    Bezpieczne do wielokrotnego wywołania.
    """
    global _cf_initialized
    if _cf_initialized:
        return

    # 1. Ustaw model PRZED importem controlflow
    model = os.getenv("CONTROLFLOW_LLM_MODEL", "openai/gemini-2.5-flash")
    os.environ["CONTROLFLOW_LLM_MODEL"] = model

    # 2. Import controlflow
    import controlflow as cf

    # 3. Patch Pydantic v2 bug (response.json(indent=2) → model_dump_json)
    _patch_pydantic_v2()

    logger.info(f"ControlFlow {cf.__version__} → model={model}")
    _cf_initialized = True


def _patch_pydantic_v2():
    """Patch ControlFlow 0.9 Pydantic v2 incompatibility."""
    try:
        import controlflow.agents.agent as agent_mod
        import inspect
        src = inspect.getsource(agent_mod.Agent._run_model)
        if "response.json(indent=2)" in src:
            path = agent_mod.__file__
            with open(path, "r") as f:
                content = f.read()
            if "response.json(indent=2)" in content:
                content = content.replace(
                    "response.json(indent=2)",
                    "response.model_dump_json(indent=2)",
                )
                with open(path, "w") as f:
                    f.write(content)
                logger.info("Patched ControlFlow Pydantic v2 bug")
    except Exception as e:
        logger.warning(f"Pydantic v2 patch skipped: {e}")


def get_cf():
    """Zwróć zainicjalizowany moduł controlflow."""
    init_controlflow()
    import controlflow as cf
    return cf
