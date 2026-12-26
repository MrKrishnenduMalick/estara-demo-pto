"""The deployment files describe the product that was agreed: four Render services, no Vercel, no secret in a file."""
import pathlib
import re

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
FILES = ["render.yaml", "deploy/render.production.yaml", "deploy/render.demo.yaml"]


@pytest.mark.parametrize("name", FILES)
def test_exactly_four_services_with_health_checks(name):
    d = yaml.safe_load((ROOT / name).read_text())
    s = {x["name"].rsplit("-", 1)[1]: x for x in d["services"]}
    assert len(d["services"]) == 4 and set(s) == {"web", "api", "voice", "worker"} and "databases" not in d
    assert all(s[k]["healthCheckPath"] for k in ("web", "api", "voice")) and s["voice"]["maxShutdownDelaySeconds"] == 300 and s["worker"]["type"] == "worker"
    assert s["api"]["preDeployCommand"] == "alembic upgrade head" and all(x["plan"] != "free" for x in d["services"])


def test_dograh_bridge_secret_is_configured_only_on_the_api():
    d = yaml.safe_load((ROOT / "render.yaml").read_text())
    services = {service["name"]: service for service in d["services"]}
    keys = {name: {item["key"] for item in service.get("envVars", []) if "key" in item} for name, service in services.items()}
    assert "DOGRAH_BRIDGE_SECRET" in keys["estara-api"]
    assert all("DOGRAH_BRIDGE_SECRET" not in keys[name] for name in ("estara-voice", "estara-worker", "estara-web"))


@pytest.mark.parametrize("name", FILES)
def test_no_secret_has_a_value_in_the_file(name):
    d = yaml.safe_load((ROOT / name).read_text())
    for v in [e for g in d["envVarGroups"] for e in g["envVars"]] + [e for s in d["services"] for e in s["envVars"]]:
        if re.search(r"KEY|SECRET|PASSWORD|DATABASE_URL", v.get("key", "")):
            assert "value" not in v, v["key"]


def test_the_demo_switch_is_only_in_the_demo_file():
    assert "DEMO_" not in (ROOT / "render.yaml").read_text() and "DEMO_MODE" in (ROOT / "deploy/render.demo.yaml").read_text()


def test_every_setting_is_in_the_example_file():
    from estara.platform.config import Settings
    text = (ROOT / ".env.example").read_text()
    missing = [n.upper() for n in Settings.model_fields if not re.search(rf"^#? ?{n.upper()}=", text, re.M)]
    assert set(missing) <= {"SESSION_MINUTES", "ALLOW_LOCAL_AUTH_IN_PRODUCTION", "TOOL_TIMEOUT_S", "TURN_TIMEOUT_S"}, missing


def test_nothing_of_the_old_product_or_vercel_is_left():
    skip = {"node_modules", ".next", "__pycache__", ".venv", "data", ".ruff_cache", ".pytest_cache", ".import_linter_cache"}
    old = re.compile("voice" + "os|ver" + "cel|live" + "kit|do" + "grah", re.I)
    allowed = {"backend/migrations", "docs", "backend/tests", "backend/estara/realestate/dograh_bridge.py", "backend/scripts/create_dograh_bridge_token.py", "backend/estara/platform/config.py", "backend/estara/modules.py", "README.md", ".env.example", "render.yaml", "deploy/render.production.yaml"}  # migrations, bridge configuration, deployment wiring, and the explicitly selected integration are intentional
    found = [str(f.relative_to(ROOT)) for f in ROOT.rglob("*") if f.is_file() and not skip & set(f.relative_to(ROOT).parts) and f.suffix in {".py", ".ts", ".tsx", ".mjs", ".md", ".yaml", ".sh", ".toml", ".css", ".example", ".json", ".js", ".ini"}
             and not any(str(f.relative_to(ROOT)).startswith(a) for a in allowed) and f.name != "package-lock.json" and old.search(f.read_text(encoding="utf-8"))]
    assert not found
