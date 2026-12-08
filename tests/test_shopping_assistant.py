from fastapi.testclient import TestClient

from backend.app import rate_limit
from backend.app.main import app
from backend.discovery.assistant.interpreter import ChatTurn, RuleInterpreter
from backend.discovery.search import routes as search_routes

from marketplace_helpers import checkout_db, market  # noqa: F401

REPLIES = "/api/v1/assistant/replies"


def turns(*messages):
    return [ChatTurn(role="user" if index % 2 == 0 else "assistant", content=text)
            for index, text in enumerate(messages)]


def test_rule_interpreter_budgets_and_clarification():
    interpreter = RuleInterpreter()
    request = interpreter.interpret(turns("Tôi cần tai nghe bluetooth dưới 500k"))
    assert request.max_price_vnd == 500_000 and "headphones" in request.query and request.clarification is None
    assert interpreter.interpret(turns("a scarf under 1.5 triệu")).max_price_vnd == 1_500_000
    assert interpreter.interpret(turns("hat for my 2 kids")).max_price_vnd is None

    ambiguous = interpreter.interpret(turns("2 hats, 100k in total"))
    assert ambiguous.clarification and "each item" in ambiguous.clarification
    resolved = interpreter.interpret(turns("2 hats, 100k in total", ambiguous.clarification, "each item"))
    assert resolved.clarification is None and resolved.max_price_vnd == 100_000 and "hats" in resolved.query
    assert interpreter.interpret(turns("dưới 200k")).clarification == "What kind of product are you looking for?"


def test_assistant_suggestions_are_eligible_and_grounded(market, monkeypatch):
    monkeypatch.setattr(rate_limit, "_windows", {})

    def unavailable(_request):
        from fastapi import HTTPException
        raise HTTPException(503, "Search temporarily unavailable")

    monkeypatch.setattr(search_routes, "request_ranking", unavailable)
    monkeypatch.setattr("backend.discovery.assistant.service.request_ranking", unavailable)
    with TestClient(app) as client:
        reply = client.post(REPLIES, json={"messages": [{"role": "user", "content": "a hat under 100k"}]})
        assert reply.status_code == 200, reply.text
        body = reply.json()
        assert body["needs_clarification"] is False and body["interpreter"] == "rules"
        assert [item["product"]["name"] for item in body["suggestions"]] == ["Hat"]
        reasons = " ".join(body["suggestions"][0]["reasons"])
        assert "“hat”" in reasons and "60 VND" in reasons and "Alpha" in reasons

        capped = client.post(REPLIES, json={"messages": [{"role": "user", "content": "hat"}], "max_price_vnd": "50"})
        assert capped.json()["suggestions"] == [] and "could not find" in capped.json()["message"]

        missing = client.post(REPLIES, json={"messages": [{"role": "user", "content": "waterproof hat"}]}).json()
        assert [item["product"]["name"] for item in missing["suggestions"]] == ["Hat"]
        assert "None of these listings confirms “waterproof”" in missing["message"]

        ask = client.post(REPLIES, json={"messages": [{"role": "user", "content": "2 hats 200k total"}]}).json()
        assert ask["needs_clarification"] is True and ask["suggestions"] == []

        for bad in ({"messages": []}, {"messages": [{"role": "assistant", "content": "hi"}]},
                    {"messages": [{"role": "user", "content": "x" * 1001}]}):
            assert client.post(REPLIES, json=bad).status_code == 422
