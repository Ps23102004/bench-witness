from types import SimpleNamespace as NS

from bw.speak import sentence, template

Z = {"left thumb": "contaminated", "right wrist": "unverifiable", "left palm": "clean"}


def test_template_names_hits_and_unknowns():
    t = template(Z)
    assert "left thumb" in t and "right wrist" in t and "clean" not in t.lower()


def test_llm_sentence_dropping_a_zone_falls_back(tmp_path):
    from bw.spend import SpendLog
    usage = {"input_tokens": 10, "output_tokens": 10, "input_tokens_details": {"cached_tokens": 0}}
    client = NS(responses=NS(create=lambda **kw: NS(output_text="Your hands look clean.", usage=usage)))
    assert sentence(Z, client, SpendLog(tmp_path / "s.jsonl")) == template(Z)
