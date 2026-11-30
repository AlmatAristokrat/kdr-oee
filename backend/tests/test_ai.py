"""ИИ-классификация: правила без интернета, классификатор с подменённым LLM, кеш и API."""

import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from app import models
from app.ai.classifier import classify_stop
from app.ai.fallback_rules import classify_by_rules
from app.ai.types import MessageInfo, NoteInfo, StopContext
from app.config import Settings
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tests.conftest import S01_DIR, read_s01

TZ = timezone(timedelta(hours=5))
START = datetime(2026, 11, 1, 9, 40, tzinfo=TZ)
LLM_SETTINGS = Settings(llm_provider="anthropic", llm_model="test-model")


def ctx(message: str | None, note: str | None, rid: str = "X-D0") -> StopContext:
    prefix = rid.split("-")[0]
    return StopContext(
        record_id=rid,
        machine_id="TPA-01",
        shift_id=prefix,
        start=START,
        end=START + timedelta(minutes=30),
        duration_s=1800,
        messages=(MessageInfo(f"{prefix}-A0", START + timedelta(seconds=7), message),) if message else (),
        note=NoteInfo(f"{prefix}-N0", START + timedelta(minutes=1), START + timedelta(minutes=30), note)
        if note
        else None,
    )


S01_D0 = ctx("Зафиксировано падение давления в контуре", "Устранили течь, после проверки запустились.", "S01-D0")
S01_D2 = ctx("Нижний уровень в бункере", "Гранулу подвезли только к концу остановки.", "S01-D2")

# Все пары «сообщение — заметка», которые встречаются в остановках S02–S10 (advanced)
ADVANCED_PAIRS = [
    ("Выбран режим настройки", "Поставили другую форму, проверили первый отлив.", "переналадка", False),
    ("Цикл остановлен с панели", "Пересчитывали тару по просьбе ОТК.", "иное", False),
    ("Нижний уровень в бункере", "Гранулу подвезли только к концу остановки.", "ожидание сырья", False),
    ("Автоматический цикл прерван", "Вернулись к работе. Подробностей в журнале нет.", "иное", True),
    (
        "Сработала защита гидронасоса",
        "В сменном журнале указано ожидание материала. Связь с аварией не подтверждена.",
        "ожидание сырья",
        True,
    ),
    ("Зафиксировано падение давления в контуре", "Устранили течь, после проверки запустились.", "поломка", False),
]


# --- Правила ------------------------------------------------------------------------------------


def test_rules_s01_breakdown() -> None:
    r = classify_by_rules(S01_D0)
    assert (r.category, r.source, r.needs_clarification) == ("поломка", "rules", False)
    assert "S01-A0" in r.explanation and "S01-N0" in r.explanation
    assert r.evidence_ids == ["S01-A0", "S01-N0"]


def test_rules_s01_material() -> None:
    r = classify_by_rules(S01_D2)
    assert (r.category, r.needs_clarification) == ("ожидание сырья", False)


@pytest.mark.parametrize(("message", "note", "category", "clarify"), ADVANCED_PAIRS)
def test_rules_advanced_stops(message: str, note: str, category: str, clarify: bool) -> None:
    r = classify_by_rules(ctx(message, note))
    assert r.category == category
    assert r.needs_clarification is clarify
    if clarify:
        assert r.clarification_question and r.confidence <= 0.6


def test_rules_missing_note_requires_clarification() -> None:
    r = classify_by_rules(ctx("Зафиксировано падение давления в контуре", None))
    assert r.category == "поломка" and r.needs_clarification
    assert "Заметки мастера" in r.clarification_question


# --- Классификатор с подменённым LLM ------------------------------------------------------------


def _answer(**overrides: object) -> str:
    base = {
        "category": "поломка",
        "confidence": 0.93,
        "explanation": "Станок сообщил о падении давления (S01-A0), мастер устранял течь (S01-N0) — это неисправность.",
        "evidence_ids": ["S01-A0", "S01-N0"],
        "needs_clarification": False,
        "clarification_question": None,
    }
    return json.dumps({**base, **overrides}, ensure_ascii=False)


class FakeLlm:
    def __init__(self, *responses: str | Exception) -> None:
        self.responses = list(responses)
        self.calls = 0

    def __call__(self, system: str, user: str) -> str:
        self.calls += 1
        assert "S01-A0" in user and "S01-N0" in user  # модель видит обе записи с их номерами
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def test_llm_valid_answer() -> None:
    llm = FakeLlm(_answer())
    r = classify_stop(S01_D0, LLM_SETTINGS, llm)
    assert (r.source, r.category, r.confidence, r.model) == ("llm", "поломка", 0.93, "test-model")
    assert llm.calls == 1


def test_llm_retries_once_on_invalid_json() -> None:
    llm = FakeLlm("не json", _answer())
    r = classify_stop(S01_D0, LLM_SETTINGS, llm)
    assert r.source == "llm" and llm.calls == 2


@pytest.mark.parametrize(
    "bad",
    [
        _answer(category="авария"),
        _answer(explanation="Это поломка оборудования, без ссылок на записи."),
        _answer(evidence_ids=["S99-A9"]),
        _answer(confidence=1.7),
    ],
)
def test_llm_invalid_twice_falls_back_to_rules(bad: str) -> None:
    llm = FakeLlm(bad, bad)
    r = classify_stop(S01_D0, LLM_SETTINGS, llm)
    assert r.source == "rules" and r.category == "поломка"
    assert llm.calls == 2


def test_llm_timeout_falls_back_without_retry() -> None:
    llm = FakeLlm(TimeoutError("timeout"))
    r = classify_stop(S01_D0, LLM_SETTINGS, llm)
    assert r.source == "rules" and llm.calls == 1


def test_llm_clarification_is_enforced_on_conflict() -> None:
    conflict = replace(S01_D0, note=replace(S01_D0.note, text="В сменном журнале указано ожидание материала."))
    llm = FakeLlm(_answer(confidence=0.9))  # модель «не заметила» противоречие
    r = classify_stop(conflict, LLM_SETTINGS, llm)
    assert r.source == "llm" and r.needs_clarification and r.confidence <= 0.6
    assert r.clarification_question


def test_no_provider_uses_rules() -> None:
    r = classify_stop(S01_D0, Settings(llm_provider="none"))
    assert r.source == "rules"


# --- Импорт, кеш и API --------------------------------------------------------------------------


def _count_classifications(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(models.StopClassification))


def test_import_classifies_and_caches(client: TestClient, session: Session) -> None:
    first = client.post("/api/import", json={"path": str(S01_DIR)}).json()
    assert first["classification"] == {
        "stops_total": 2,
        "classified": 2,
        "cached": 0,
        "by_source": {"llm": 0, "rules": 2},
    }
    second = client.post("/api/import", json={"path": str(S01_DIR)}).json()
    assert second["classification"]["classified"] == 0 and second["classification"]["cached"] == 2

    # Изменилась заметка — переклассифицируется только эта остановка
    notes = read_s01()["notes.csv"].decode("utf-8-sig").replace("Устранили течь", "Устранили течь масла")
    files = [("files", ("notes.csv", notes.encode("utf-8-sig"), "text/csv"))]
    third = client.post("/api/import", files=files).json()
    assert third["classification"]["classified"] == 1
    assert _count_classifications(session) == 3


def test_demo_scenario_s01(client: TestClient) -> None:
    """Сценарий защиты: S01-D0 → «поломка» с обеими записями → мастер ставит «иное» → 50 мин и 76 % на месте."""
    client.post("/api/import", json={"path": str(S01_DIR)})

    card = client.get("/api/stops/S01-D0").json()
    assert card["duration_min"] == 30
    assert card["machine_message"] == {
        "record_id": "S01-A0",
        "time": "2026-11-01T09:40:07+05:00",
        "text": "Зафиксировано падение давления в контуре",
    }
    assert card["master_note"]["record_id"] == "S01-N0"
    assert card["master_note"]["text"] == "Устранили течь, после проверки запустились."
    assert card["master_note"]["start"] == "2026-11-01T09:41:00+05:00"
    assert card["ai"]["category"] == "поломка" and card["final_category"] == "поломка"
    assert set(card["ai"]["evidence_ids"]) == {"S01-A0", "S01-N0"}
    assert card["master_decision"] is None

    resp = client.post("/api/stops/S01-D0/decision", json={"category": "иное", "comment": "проверка"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["stop"]["final_category"] == "иное"
    assert body["stop"]["ai"]["category"] == "поломка"  # вывод ИИ сохраняется рядом с решением
    assert body["stop"]["master_decision"]["comment"] == "проверка"
    assert body["shift"]["minutes_by_reason"] == {"поломка": 0, "переналадка": 0, "ожидание сырья": 20, "иное": 30}
    assert body["shift"]["downtime_min"] == 50
    assert body["shift"]["oee_pct"] == 76.0

    # Решение сохранено: видно и в журнале остановок, и в summary
    stops = client.get("/api/shifts/S01/stops").json()
    assert stops[0]["final_category"] == "иное" and stops[0]["decided_by_master"] is True
    summary = client.get("/api/shifts/S01/summary").json()
    assert summary["minutes_by_reason"]["иное"] == 30 and summary["oee_pct"] == 76.0


def test_decision_history_and_validation(client: TestClient) -> None:
    client.post("/api/import", json={"path": str(S01_DIR)})
    client.post("/api/stops/S01-D0/decision", json={"category": "иное"})
    card = client.post("/api/stops/S01-D0/decision", json={"category": "поломка", "author": "Иванов"}).json()["stop"]
    assert [d["category"] for d in card["decision_history"]] == ["поломка", "иное"]
    assert card["master_decision"]["author"] == "Иванов"

    bad = client.post("/api/stops/S01-D0/decision", json={"category": "авария"})
    assert bad.status_code == 422
    assert bad.json()["detail"].startswith("Недопустимая категория «авария»")

    assert client.post("/api/stops/S01-R0/decision", json={"category": "иное"}).status_code == 404
    assert client.get("/api/stops/NOPE").status_code == 404


def test_force_reclassify_keeps_master_decision(client: TestClient, session: Session) -> None:
    client.post("/api/import", json={"path": str(S01_DIR)})
    client.post("/api/stops/S01-D0/decision", json={"category": "иное"})

    cached = client.post("/api/stops/S01-D0/classify").json()
    assert _count_classifications(session) == 2  # без force — из кеша
    forced = client.post("/api/stops/S01-D0/classify?force=true").json()
    assert _count_classifications(session) == 3
    assert forced["ai"]["classified_at"] >= cached["ai"]["classified_at"]
    assert forced["final_category"] == "иное"


# --- Вызовы SDK провайдеров (клиенты подменены, сеть не используется) ----------------------------


class _FakeAnthropicClient:
    last_init: dict = {}
    last_parse: dict = {}
    stop_reason = "end_turn"

    def __init__(self, **kwargs: object) -> None:
        _FakeAnthropicClient.last_init = kwargs
        self.messages = self

    def parse(self, **kwargs: object):
        from app.ai.classifier import LlmAnswer

        _FakeAnthropicClient.last_parse = kwargs
        parsed = None if self.stop_reason == "refusal" else LlmAnswer.model_validate_json(_answer())

        class Response:
            stop_reason = self.stop_reason
            parsed_output = parsed

        return Response()


def test_anthropic_request_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    import anthropic

    monkeypatch.setattr(anthropic, "Anthropic", _FakeAnthropicClient)
    settings = Settings(llm_provider="anthropic", llm_model="", llm_timeout_s=7, anthropic_api_key="sk-test")
    r = classify_stop(S01_D0, settings)

    assert r.source == "llm" and r.model == "claude-opus-5-5"  # модель по умолчанию
    assert _FakeAnthropicClient.last_init["timeout"] == 7
    call = _FakeAnthropicClient.last_parse
    assert call["model"] == "claude-opus-5-5"
    assert call["output_format"].__name__ == "LlmAnswer"
    assert "S01-A0" in call["messages"][0]["content"]


def test_anthropic_refusal_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    import anthropic

    monkeypatch.setattr(anthropic, "Anthropic", _FakeAnthropicClient)
    monkeypatch.setattr(_FakeAnthropicClient, "stop_reason", "refusal")
    r = classify_stop(S01_D0, Settings(llm_provider="anthropic"))
    assert r.source == "rules"


def test_openai_compatible_endpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    import openai

    seen: dict = {}

    class FakeOpenAI:
        def __init__(self, **kwargs: object) -> None:
            seen["init"] = kwargs
            self.chat = self
            self.completions = self

        def create(self, **kwargs: object):
            seen["create"] = kwargs

            class Msg:
                content = _answer()

            class Choice:
                message = Msg()

            class Response:
                choices = [Choice()]

            return Response()

    monkeypatch.setattr(openai, "OpenAI", FakeOpenAI)
    for settings, base_url, api_key in [
        (Settings(llm_provider="ollama", llm_model="qwen2.5:7b"), "http://localhost:11434/v1", "ollama"),
        (
            Settings(
                llm_provider="openai",
                llm_model="gemma4",
                openai_api_key="sk-test",
                openai_base_url="https://llm.example/v1",
            ),
            "https://llm.example/v1",
            "sk-test",
        ),
    ]:
        seen.clear()
        r = classify_stop(S01_D0, settings)
        assert r.source == "llm" and r.model == settings.llm_model
        assert seen["init"]["base_url"] == base_url
        assert seen["init"]["api_key"] == api_key
        assert seen["create"]["response_format"] == {"type": "json_object"}


def test_ollama_without_model_uses_rules() -> None:
    assert classify_stop(S01_D0, Settings(llm_provider="ollama", llm_model="")).source == "rules"


# --- Резервная классификация по эмбеддингам -----------------------------------------------------


def _fake_embed(_client: object, _model: str, texts: list[str]) -> list[list[float]]:
    vectors = []
    for text in texts:
        if "переналад" in text:
            vectors.append([0.0, 1.0, 0.0, 0.0])
        elif "ожидание сырья" in text or "гранул" in text or "бункер" in text:
            vectors.append([0.0, 0.0, 1.0, 0.0])
        elif "поломк" in text or "давлен" in text or "течь" in text:
            vectors.append([1.0, 0.0, 0.0, 0.0])
        else:
            vectors.append([0.0, 0.0, 0.0, 1.0])
    return vectors


def _embedding_settings(model: str) -> Settings:
    return Settings(
        llm_provider="openai",
        llm_model="gemma4",
        openai_api_key="sk-test",
        openai_base_url="https://llm.example/v1",
        embeddings_base_url="https://llm.example/v1",
        embeddings_api_key="sk-emb",
        embeddings_model=model,
    )


def test_embeddings_classifier_returns_model_result(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.ai import embeddings

    monkeypatch.setattr(embeddings, "_embed", _fake_embed)
    result = embeddings.classify_by_embeddings(S01_D0, _embedding_settings("test-emb-a"))
    assert result is not None
    assert (result.category, result.source, result.model) == ("поломка", "embeddings", "test-emb-a")
    assert "S01-A0" in result.explanation and "S01-N0" in result.explanation


def test_llm_failure_uses_embeddings_before_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.ai import embeddings

    monkeypatch.setattr(embeddings, "_embed", _fake_embed)
    result = classify_stop(S01_D0, _embedding_settings("test-emb-b"), FakeLlm(TimeoutError("timeout")))
    assert (result.category, result.source) == ("поломка", "embeddings")


def test_no_embeddings_uses_rules() -> None:
    settings = Settings(
        llm_provider="openai",
        llm_model="gemma4",
        openai_api_key="sk-test",
        embeddings_base_url="",
        embeddings_api_key="",
        embeddings_model="",
    )
    result = classify_stop(S01_D0, settings, FakeLlm(TimeoutError("timeout")))
    assert result.source == "rules"


def test_api_serializes_embeddings_source(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app import stop_service
    from app.ai.types import ClassificationResult

    result = ClassificationResult(
        category="поломка",
        confidence=0.53,
        explanation="Записи S01-A0 и S01-N0 ближе всего к категории «поломка».",
        evidence_ids=["S01-A0", "S01-N0"],
        needs_clarification=False,
        clarification_question=None,
        source="embeddings",
        model="text-1024",
    )
    monkeypatch.setattr(stop_service, "classify_stop", lambda _ctx: result)
    client.post("/api/import", json={"path": str(S01_DIR)})
    card = client.get("/api/stops/S01-D0").json()
    assert (card["ai"]["source"], card["ai"]["model"]) == ("embeddings", "text-1024")
