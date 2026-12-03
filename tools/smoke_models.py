"""Exercise selected providers, reasoning and confirmation through the local HTTP API."""

import json
import os
import tempfile
import time
from pathlib import Path

from smoke import _writing_answer, await_job, local_app, mock_model


def _wait(request, route, expected):
    expires = time.monotonic() + 12
    while time.monotonic() < expires:
        project = request(route)
        status = project["job"]["status"]
        if status == expected:
            return project
        assert status == "running", project["job"]
        time.sleep(.03)
    raise TimeoutError(f"Expected model task status {expected}")


def _answer(auth):
    def answer(body, headers):
        auth.append(headers.get("Authorization"))
        payload = json.loads(body["messages"][-1]["content"])
        if payload.get("request") == "返回空结果":
            return ""
        return _writing_answer(body, headers)
    return answer


def _selection(provider, model, effort, mode):
    return {"provider_id": provider, "model_id": model, "reasoning_effort": effort, "mode": mode}


def _outbound(calls):
    return [json.loads(body["messages"][-1]["content"]) for _, body in calls]


def _exercise_modes(request, first, second, first_auth, second_auth):
    alpha = {"id": "alpha", "name": "Alpha fixture", "baseUrl": first[0], "apiKey": "fixture-alpha-not-live",
             "models": [{"id": "plain", "name": "alpha-plain", "reasoning": False},
                        {"id": "detailed", "name": "alpha-detailed", "label": "Alpha detailed", "reasoning": True}]}
    beta = {"id": "beta", "name": "Beta fixture", "baseUrl": second[0], "apiKey": "fixture-beta-not-live",
            "models": [{"id": "fast", "name": "beta-fast"}, {"id": "deep", "name": "beta-deep"}]}
    default = {"providerId": "alpha", "modelId": "plain"}
    settings = request("/api/settings", {"modelProviders": [alpha, beta], "modelSelection": default})
    assert settings["modelSelection"] == default
    assert [len(item["models"]) for item in settings["modelProviders"]] == [2, 2]
    assert all(item["hasKey"] for item in settings["modelProviders"])
    assert all("apiKey" not in item for item in settings["modelProviders"])
    assert "fixture-alpha-not-live" not in json.dumps(settings)
    renamed = [{key: value for key, value in item.items() if key != "apiKey"} for item in (alpha, beta)]
    renamed[1]["name"] = "Beta renamed"
    changed = request("/api/settings", {"modelProviders": renamed, "modelSelection": default})
    assert all(item["hasKey"] for item in changed["modelProviders"])
    request("/api/settings", {"modelSelection": {"providerId": "alpha", "modelId": "deep"}}, expected=400)

    project = request("/api/projects", {"title": "Multi-model conversation"})
    route = "/api/projects/" + project["id"]
    source = "Public project evidence for the output."
    allowed = request(route + "/sources", {"name": "allowed", "text": source})["sources"][0]["id"]
    secret = "PRIVATE_SOURCE_SHOULD_NOT_BE_SENT"
    request(route + "/sources", {"name": "private", "text": secret})
    request(route + "/run", {**_selection("alpha", "plain", "high", "plan"), "instruction": "测试"}, expected=400)
    request(route + "/run", {**_selection("alpha", "deep", "auto", "plan"), "instruction": "测试"}, expected=400)
    assert not first[1] and not second[1]

    plan = {**_selection("beta", "deep", "high", "plan"), "instruction": "只列计划", "source_ids": [allowed]}
    request(route + "/run", plan)
    planned = _wait(request, route, "done")
    assert not planned["versions"] and not planned["content"]
    assert planned["messages"][-1]["intent"] == "plan"
    assert len(second[1]) == 1 and not first[1]
    assert second[1][0][1]["model"] == "beta-deep" and second[1][0][1]["reasoning_effort"] == "high"
    assert second_auth == ["Bearer fixture-beta-not-live"]
    assert source not in json.dumps(_outbound(second[1]))

    ask = {**_selection("alpha", "detailed", "low", "ask"), "instruction": "根据授权资料拟稿",
           "source_ids": [allowed]}
    request(route + "/run", ask)
    pending = _wait(request, route, "awaiting_confirmation")
    token = pending["job"]["token"]
    assert not pending["versions"] and not pending["content"] and len(first[1]) == 1
    assert "fixture-alpha-not-live" not in json.dumps(pending)
    assert first[1][0][1]["model"] == "alpha-detailed" and first[1][0][1]["reasoning_effort"] == "low"
    assert source not in json.dumps(_outbound(first[1]))
    request(route + "/run/confirm", {"token": "stale", "confirm": True}, expected=409)
    request(route + "/run", plan, expected=409)
    request("/api/settings", {"modelSelection": {"providerId": "beta", "modelId": "fast"}})
    request(route + "/run/confirm", {"token": token, "confirm": True})
    drafted, _ = await_job(request, route)
    assert len(drafted["versions"]) == 1 and source in drafted["content"]
    assert secret not in json.dumps(_outbound(first[1])) and len(second[1]) == 1
    assert len(first[1]) >= 4 and all(body["model"] == "alpha-detailed" and body["reasoning_effort"] == "low"
                                     for _, body in first[1])
    assert first_auth == ["Bearer fixture-alpha-not-live"] * len(first[1])
    request(route + "/run/confirm", {"token": token, "confirm": True}, expected=409)

    request(route + "/run", ask)
    pending = _wait(request, route, "awaiting_confirmation")
    request(route + "/run/confirm", {"token": pending["job"]["token"], "confirm": False})
    canceled = _wait(request, route, "done")
    assert canceled["versions"] == drafted["versions"]

    calls_before = len(second[1])
    full = {**_selection("beta", "fast", "auto", "full"), "instruction": "立即执行", "source_ids": []}
    request(route + "/run", full)
    completed, _ = await_job(request, route)
    assert len(completed["versions"]) == 2
    actual = second[1][calls_before:]
    assert actual and all(body["model"] == "beta-fast" and "reasoning_effort" not in body for _, body in actual)
    assert source not in json.dumps(_outbound(actual)) and secret not in json.dumps(_outbound(actual))

    # Standalone generation uses its explicit selection rather than the account default.
    previous = len(first[1])
    result = request("/api/studio/generate", {"requirements": "由指定模型生成模板",
                                             **_selection("alpha", "detailed", "medium", "full")})
    assert result["mode"] == "model" and len(first[1]) == previous + 1
    assert first[1][-1][1]["model"] == "alpha-detailed" and first[1][-1][1]["reasoning_effort"] == "medium"
    assert first_auth[-1] == "Bearer fixture-alpha-not-live"

    request(route + "/run", {**full, "instruction": "返回空结果"})
    failed = _wait(request, route, "error")
    assert failed["versions"] == completed["versions"] and failed["content"] == completed["content"]

    original_id = settings["account"]["id"]
    request("/api/accounts", {"action": "create", "name": "No model fixture"})
    assert request("/api/settings")["modelProviders"] == []
    request("/api/accounts", {"action": "switch", "id": original_id})
    assert request("/api/settings")["modelSelection"] == {"providerId": "beta", "modelId": "fast"}


def exercise_models(request):
    original = request("/api/settings")["account"]["id"]
    request("/api/accounts", {"action": "create", "name": "Multi-model regression"})
    try:
        first_auth, second_auth = [], []
        with mock_model(_answer(first_auth)) as first, mock_model(_answer(second_auth)) as second:
            _exercise_modes(request, first, second, first_auth, second_auth)
    finally:
        request("/api/accounts", {"action": "switch", "id": original})
    print("PASS multiple providers and models, per-model reasoning, plan, approval scope, and no generation fallback")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="FormaLex model settings ", ignore_cleanup_errors=os.name == "nt") as temp:
        with local_app(Path(temp)) as request:
            exercise_models(request)
