import json
from pathlib import Path

import requests


def test_all_sample_calls_match_expected_responses(base_url):
    samples = json.loads(Path("data/sample_calls.json").read_text(encoding="utf-8"))
    faqs = json.loads(Path("data/faqs.json").read_text(encoding="utf-8"))
    internal_faq_ids = {f["faq_id"] for f in faqs if f.get("audience") == "internal"}

    for sample in samples:
        tool = sample["tool"]
        resp = requests.post(f"{base_url}/tools/{tool}", json=sample["request"], timeout=5)
        assert resp.status_code == 200
        body = resp.json()
        if tool == "search_faqs":
            assert body["ok"] is True
            results = body["data"]["results"]
            expected_results = sample["response"]["data"]["results"]
            assert results and results[0] == expected_results[0], f"Mismatch for {tool} top result: {body}"
            returned_ids = {r["faq_id"] for r in results}
            assert returned_ids.isdisjoint(internal_faq_ids), f"Internal FAQs exposed: {returned_ids & internal_faq_ids}"
        else:
            assert body == sample["response"], f"Mismatch for {tool}: {body}"
