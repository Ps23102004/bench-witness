import json
from types import SimpleNamespace as NS

import pytest

from bw.phys import judge as pj
from bw.phys.fit import fit_all
from bw.phys.judge import ChoiceRejected, choose_model, lowest_aic
from bw.spend import SpendCapExceeded, SpendLog
from phys_synth import free_fall, pendulum

USAGE = {"input_tokens": 3000, "output_tokens": 500, "input_tokens_details": {"cached_tokens": 0}}


class FakeClient:
    def __init__(self, choice):
        self.choice, self.requests = choice, []
        self.responses = NS(create=self._respond)

    def _respond(self, **kw):
        self.requests.append(kw)
        return NS(output_text=json.dumps(self.choice), usage=USAGE)


def choice(model="damped_pendulum", params=("g", "T")):
    return {"chosen_model": model, "reason": "periodic decay", "physical_params": list(params),
            "caveats": ["small-angle"], "confidence": 0.8}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    t, x, y, _ = pendulum()
    return fit_all(t, x, y, length_m=0.5), SpendLog(tmp_path / "spend.jsonl", cap_usd=90.0)


def test_schema_and_request_shape(env):
    fits, spend = env
    c = FakeClient(choice())
    out = choose_model(c, fits, spend=spend)
    req = c.requests[0]
    assert req["model"] == "muse-wonder-1.0"
    fmt = req["text"]["format"]
    assert fmt["type"] == "json_schema" and fmt["schema"] is pj.SCHEMA
    assert "$ref" not in json.dumps(pj.SCHEMA)
    assert set(pj.SCHEMA["required"]) == {"chosen_model", "reason", "physical_params", "caveats", "confidence"}
    assert "damped_pendulum" in json.dumps(req["input"])  # the table is sent, not a video
    assert out["chosen_model"] == "damped_pendulum" and out["source"] == "wonder"


def test_code_owns_the_numbers(env):
    fits, spend = env
    out = choose_model(FakeClient(choice(params=("g", "T", "bogus"))), fits, spend=spend)
    row = next(f for f in fits if f["model"] == "damped_pendulum")
    assert out["physical_params"]["g"]["value"] == row["derived"]["g"]["value"]
    assert "bogus" not in out["physical_params"]
    assert any("bogus" in c for c in out["caveats"])


def test_unknown_model_is_rejected(env):
    fits, spend = env
    with pytest.raises(ChoiceRejected, match="not_a_model"):
        choose_model(FakeClient(choice("not_a_model")), fits, spend=spend)


def test_cached_and_spend_recorded(env):
    fits, spend = env
    c = FakeClient(choice())
    choose_model(c, fits, spend=spend)
    choose_model(c, fits, spend=spend)
    assert len(c.requests) == 1
    rec = json.loads(spend.path.read_text().splitlines()[0])
    assert rec["model"] == "muse-wonder-1.0" and rec["cost_usd"] > 0


def test_spend_cap_checked_before_request(env, tmp_path):
    fits, _ = env
    spend = SpendLog(tmp_path / "s2.jsonl", cap_usd=0.0001)
    c = FakeClient(choice())
    with pytest.raises(SpendCapExceeded):
        choose_model(c, fits, spend=spend)
    assert c.requests == []


def test_no_wonder_picks_lowest_aic_without_a_client(env):
    fits, _ = env
    out = choose_model(None, fits, no_wonder=True)
    assert out["chosen_model"] == "damped_pendulum" and out["source"] == "lowest_aic"
    assert out["physical_params"]["g"]["value"] > 9
    t, x, y = free_fall()
    assert choose_model(None, fit_all(t, x, y), no_wonder=True)["chosen_model"] == "free_fall"


def test_lowest_aic_breaks_oscillator_tie_by_axis():
    t, x, y, _ = pendulum()  # swings along x -> pendulum, not spring
    fits = fit_all(t, x, y)
    assert lowest_aic(fits)["model"] == "damped_pendulum"
    assert lowest_aic([{"model": "a", "aic": 1.0, "prior": 1}, {"model": "b", "aic": 1.0, "prior": 0}])["model"] == "b"
