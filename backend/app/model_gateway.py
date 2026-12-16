from __future__ import annotations

from collections.abc import Callable

import httpx
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from backend.app.config import Settings
from backend.app.db import create_db_engine
from backend.app.usage_ledger import SqlAlchemyUsageLedger
from backend.gateway import ModelCallLayer, UsageLedger
from backend.model.provider import DEEPSEEK_MODEL_ID, DeepSeekProvider, ModelProvider


def build_model_call_layer(
    settings: Settings,
    *,
    model_provider: ModelProvider | None = None,
    ledger: UsageLedger | None = None,
    engine: Engine | None = None,
    session_factory: sessionmaker[Session] | None = None,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] | None = None,
    clock: Callable[[], float] | None = None,
) -> ModelCallLayer:
    """Build the budget-aware model call layer with locked fast/strong tiers.

    Default construction owns two DeepSeekProvider instances (fast disabled,
    strong enabled, provider-level max_retries=0 because the gateway retries).
    Injecting ``model_provider`` wraps that single provider for both tiers, so
    CI/scripted and Real overrides share one provider while the ledger still
    records each requested tier's thinking mode.
    """

    owned_resources: list[object] = []
    resolved_ledger: UsageLedger
    if ledger is not None:
        resolved_ledger = ledger
    else:
        if engine is None and session_factory is None:
            engine = create_db_engine(settings.resolved_database_url())
            owned_resources.append(engine)
        resolved_ledger = SqlAlchemyUsageLedger(
            engine=engine, session_factory=session_factory
        )
    if model_provider is not None:
        return ModelCallLayer(
            model_provider=model_provider,
            ledger=resolved_ledger,
            max_retries=settings.deepseek_max_retries,
            sleep=sleep,
            clock=clock,
            owned_resources=owned_resources,
        )
    fast_provider = DeepSeekProvider(
        api_key=settings.deepseek_api_key,
        base_url=settings.deepseek_base_url,
        model=DEEPSEEK_MODEL_ID,
        thinking="disabled",
        timeout_seconds=settings.deepseek_timeout_seconds,
        max_retries=0,
        input_price_cny_per_million=settings.deepseek_input_price_cny_per_million,
        output_price_cny_per_million=settings.deepseek_output_price_cny_per_million,
        transport=transport,
        sleep=sleep,
        clock=clock,
    )
    strong_provider = DeepSeekProvider(
        api_key=settings.deepseek_api_key,
        base_url=settings.deepseek_base_url,
        model=DEEPSEEK_MODEL_ID,
        thinking="enabled",
        timeout_seconds=settings.deepseek_timeout_seconds,
        max_retries=0,
        input_price_cny_per_million=settings.deepseek_input_price_cny_per_million,
        output_price_cny_per_million=settings.deepseek_output_price_cny_per_million,
        transport=transport,
        sleep=sleep,
        clock=clock,
    )
    return ModelCallLayer(
        fast_provider=fast_provider,
        strong_provider=strong_provider,
        ledger=resolved_ledger,
        max_retries=settings.deepseek_max_retries,
        sleep=sleep,
        clock=clock,
        owned_providers=[fast_provider, strong_provider],
        owned_resources=owned_resources,
    )
