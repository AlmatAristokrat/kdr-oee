"""Границы слоёв. Проверяется статически по AST — без импорта модулей.

Импорт в тесте потянул бы реальные зависимости и превратил проверку архитектуры в тест
окружения; разбор исходника отвечает ровно на нужный вопрос: «какие пакеты тянет этот модуль».
"""

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"

# Ядро: формулы OEE, привязка записей к остановке, правила классификации.
# Всё это должно считаться и тестироваться без БД, сети и веб-стека.
PURE_MODULES = ("oee.py", "matching.py", "ai/fallback_rules.py", "ai/types.py")

# Что ядру запрещено тянуть: веб-стек, ORM, HTTP-клиенты, SDK моделей.
FORBIDDEN_IN_CORE = {"fastapi", "starlette", "sqlalchemy", "httpx", "anthropic", "openai", "pydantic", "uvicorn"}


def imported_roots(path: Path) -> set[str]:
    """Корневые пакеты всех абсолютных импортов в файле."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


@pytest.mark.parametrize("relative", PURE_MODULES)
def test_core_has_no_io_dependencies(relative: str) -> None:
    leaked = imported_roots(APP / relative) & FORBIDDEN_IN_CORE
    assert not leaked, (
        f"{relative} импортирует {sorted(leaked)}: ядро расчёта должно быть чистым, "
        f"иначе формулы нельзя проверить без БД и сети"
    )


def test_api_uses_ai_only_through_the_package_surface() -> None:
    """Роутеры видят `app.ai` целиком, но не лезут в его внутренние модули.

    Классификация идёт через `stop_service`, а отчёт о готовности провайдера берёт
    `llm_available`/`embeddings_available` из пакета — а не из `app.ai.classifier`.
    """
    offenders = []
    for path in sorted((APP / "api").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            module = getattr(node, "module", None)
            if isinstance(node, ast.ImportFrom) and module and module.startswith("app.ai."):
                offenders.append(f"api/{path.name} → {module}")
    assert not offenders, offenders


def test_config_depends_on_nothing_in_app() -> None:
    """Настройки — фундамент: их импортируют все, они не импортируют ничего из app."""
    leaked = {name for name in imported_roots(APP / "config.py") if name == "app"}
    assert not leaked, "app/config.py не должен импортировать модули приложения"


# Порядок зависимостей внутри пакета импорта: каждый модуль вправе импортировать только предыдущие.
# Цепочка держит файлы маленькими: 823 строки в одном модуле разъехались ровно потому, что границы
# были только в комментариях, а не в проверке.
IMPORTER_CHAIN = ("errors", "results", "parsing", "consistency", "store", "discovery", "cli")


def test_importer_package_imports_only_backwards() -> None:
    order = {name: index for index, name in enumerate(IMPORTER_CHAIN)}
    for name, index in order.items():
        tree = ast.parse((APP / "importer" / f"{name}.py").read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            module = getattr(node, "module", None) or ""
            if not module.startswith("app.importer."):
                continue
            target = module.split(".")[2]
            if target in order:
                assert order[target] < index, (
                    f"importer/{name}.py импортирует importer/{target}.py — обратная зависимость; "
                    f"порядок только такой: {list(IMPORTER_CHAIN)}"
                )
