from __future__ import annotations

import pathlib
from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from .explorer import WorkflowExplorerV5
from .models import ApplicationModelV5, ExplorationBudgets, ExplorationConfig
from .neo4j_store import persist_v5_model_to_neo4j

OUT_DIR = pathlib.Path(__file__).resolve().parent.parent / "outputs"
OUT_DIR.mkdir(parents=True, exist_ok=True)


class ExploreRequest(BaseModel):
    target_url: str
    mode: Literal["deterministic", "hybrid"] = "hybrid"
    max_actions: int = 60
    max_duration_seconds: float = 90.0
    max_repeat_samples: int = 2
    persist_neo4j: bool = False


def create_app() -> FastAPI:
    app = FastAPI(title="QA-Engine V5 (Phase 1)", version="5.0.0-alpha")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": "5.0.0-alpha"}

    @app.post("/api/v5/phase1/explore", response_model=ApplicationModelV5)
    async def explore(req: ExploreRequest) -> ApplicationModelV5:
        cfg = ExplorationConfig(
            target_url=req.target_url,
            mode=req.mode,
            budgets=ExplorationBudgets(
                max_actions=req.max_actions,
                max_duration_seconds=req.max_duration_seconds,
                max_repeat_samples=req.max_repeat_samples,
            ),
        )
        model = await WorkflowExplorerV5(cfg).run()
        out_path = OUT_DIR / f"{model.run_id}.json"
        out_path.write_text(model.model_dump_json(indent=2), encoding="utf-8")
        if req.persist_neo4j:
            persist_v5_model_to_neo4j(model)
        return model

    return app


app = create_app()
