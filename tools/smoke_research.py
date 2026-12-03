"""Test search approval, model recommendations and persistent research scope."""

import json
import os
import sys
import tempfile
import threading
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from smoke import ROOT, _writing_answer, await_job, http_client, mock_model


_MODEL_CHOICE = {"provider_id": "chosen", "model_id": "research", "reasoning_effort": "high"}
_RELEVANT = "PERMITTED_RESEARCH_FIXTURE_27 source passage"
_DISTRACTOR = "VISIBLE_BUT_NOT_SELECTED_54 irrelevant passage"
_OUTSIDE = "OUTSIDE_RESEARCH_SCOPE_82 excluded passage"
_VAULT_PASSWORD = "research fixture password"


def _payload(body):
    return json.loads(body["messages"][-1]["content"])


def _fixture_model(body, headers):
    payload = _payload(body)
    if "scope" in payload and "requirement" in payload:
        return {"queries": ["laminate strength"]}
    if "candidates" in payload:
        recommended = next((item for item in payload["candidates"]
                            if "PERMITTED_RESEARCH_FIXTURE_27" in item["excerpt"]), payload["candidates"][0])
        identifier = recommended["id"]
        return {"recommendations": [{"id": identifier, "reason": "相关且可核对。"},
                                    {"id": identifier, "reason": "重复结果。"},
                                    {"id": "invented-source", "reason": "不能出现在结果中。"}]}
    return _writing_answer(body, headers)


def _providers(request, default_endpoint, chosen_endpoint):
    return request("/api/settings", {
        "modelProviders": [
            {"id": "default", "name": "Unused fixture", "baseUrl": default_endpoint,
             "models": [{"id": "basic", "name": "fixture-default"}]},
            {"id": "chosen", "name": "Chosen fixture", "baseUrl": chosen_endpoint,
             "models": [{"id": "research", "name": "fixture-research", "reasoning": True}]},
        ],
        "modelSelection": {"providerId": "default", "modelId": "basic"},
    })


@contextmanager
def _account(request, label):
    previous = request("/api/settings")["account"]["id"]
    request("/api/accounts", {"action": "create", "name": label})
    try:
        yield request("/api/settings")["account"]["id"]
    finally:
        request("/api/accounts", {"action": "switch", "id": previous})


def _test_recommendation(request, selected_calls):
    title = "Research scope fixture"
    project = request("/api/projects", {"title": title})
    route = "/api/projects/" + project["id"]
    relevant = request(route + "/sources", {"name": "Relevant", "text": _RELEVANT})["sources"][-1]["id"]
    distractor = request(route + "/sources", {"name": "Distractor", "text": _DISTRACTOR})["sources"][-1]["id"]
    outside = request(route + "/sources", {"name": "Unselected", "text": _OUTSIDE})["sources"][-1]["id"]
    assert request(route).get("source_selection") is None

    options = {"requirement": "Identify the key evidence", "source_ids": [relevant, distractor], **_MODEL_CHOICE}
    calls_before = len(selected_calls)
    request(route + "/research/recommend", options, expected=409)
    preview = request(route + "/research/recommend", {**options, "preview": True})["preview"]
    assert len(selected_calls) == calls_before
    assert preview["model"] == "fixture-research"
    payload = preview["payload"]
    assert {item["id"] for item in payload["candidates"]} == {relevant, distractor}
    assert _OUTSIDE not in json.dumps(payload)

    request(route + "/research/recommend", {**options, "source_ids": [relevant, outside],
                                           "confirmed": True, "preview_token": preview["token"]}, expected=409)
    assert len(selected_calls) == calls_before
    preview = request(route + "/research/recommend", {**options, "preview": True})["preview"]
    confirmed = {**options, "confirmed": True, "preview_token": preview["token"]}
    result = request(route + "/research/recommend", confirmed)
    assert len(selected_calls) == calls_before + 1
    _, outbound = selected_calls[-1]
    assert outbound["model"] == "fixture-research" and outbound["reasoning_effort"] == "high"
    assert _payload(outbound) == payload
    assert [item["id"] for item in result["items"]] == [relevant]
    assert result["items"][0]["reason"] == "相关且可核对。"
    assert request(route).get("source_selection") is None
    request(route + "/research/recommend", confirmed, expected=409)

    selected = request(route + "/research/select", {"token": result["token"], "ids": [relevant]})
    assert selected["source_selection"] == [relevant]
    assert len(selected["sources"]) == 3
    assert request(route)["source_selection"] == [relevant]

    start = len(selected_calls)
    request(route + "/run", {"instruction": "Draft from the approved research scope", "mode": "full",
                             **_MODEL_CHOICE})
    drafted, _ = await_job(request, route)
    assert drafted["job"]["source_ids"] == [relevant]
    sent = json.dumps([_payload(body) for _, body in selected_calls[start:]], ensure_ascii=False)
    assert _RELEVANT in sent
    assert _DISTRACTOR not in sent and _OUTSIDE not in sent

    backup = request("/api/backup")
    assert request("/api/backup", {"backup": backup})["imported"] == 1
    restored_id = next(item["id"] for item in request("/api/projects")
                       if item["title"] == title and item["id"] != project["id"])
    restored = request("/api/projects/" + restored_id)
    assert len(restored["source_selection"]) == 1
    assert [item["name"] for item in restored["sources"] if item["id"] in restored["source_selection"]] == ["Relevant"]
    assert request(route + "/source-selection", {"ids": []})["source_selection"] == []
    start = len(selected_calls)
    request(route + "/run", {"instruction": "Write without project sources", "mode": "full", **_MODEL_CHOICE})
    no_sources, _ = await_job(request, route)
    assert no_sources["job"]["source_ids"] == []
    assert _RELEVANT not in json.dumps([_payload(body) for _, body in selected_calls[start:]])
    assert request(route + "/source-selection", {"ids": [outside]})["source_selection"] == [outside]
    removed = request(route + "/remove-source", {"id": outside})
    assert removed["source_selection"] == []
    assert request(route + "/source-selection", {"ids": None})["source_selection"] is None


def exercise_research(request):
    """Run against a real packaged HTTP server without using external search."""
    with _account(request, "Research recommendation fixture"):
        with mock_model(_fixture_model) as default, mock_model(_fixture_model) as chosen:
            _providers(request, default[0], chosen[0])
            _test_recommendation(request, chosen[1])
            assert not default[1]
    print("PASS confirmed AI source recommendations, exact writing scope, backup and reset")


def _public_provider(url, params):
    if url == "https://api.crossref.org/works":
        assert params["query.bibliographic"] == "laminate strength"
        return {"message": {"items": [
            {"DOI": "10.5555/formalex.fixture", "title": ["Laminate research fixture"],
             "published": {"date-parts": [[2022]]}, "abstract": "<p>Verified fixture abstract.</p>",
             "container-title": ["Fixture Proceedings"]},
            {"DOI": "javascript:invalid", "title": ["Discard invalid fixture"]},
        ]}}
    assert url == "https://en.wikipedia.org/w/api.php"
    assert params["srsearch"] == "laminate strength"
    return {"query": {"search": [
        {"pageid": 420001, "title": "Encyclopedia fixture", "snippet": "A <span>short</span> excerpt."},
    ]}}


@contextmanager
def _source_application(directory):
    sys.path.insert(0, str(ROOT))
    from server import Handler, Workspace

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as app:
        app.workspace = Workspace(directory)
        worker = threading.Thread(target=app.serve_forever, daemon=True)
        worker.start()
        try:
            yield http_client(f"http://127.0.0.1:{app.server_port}")
        finally:
            app.shutdown()
            worker.join()


def _test_online_import(request, directory, chosen_calls, account):
    workspace = "/api/projects"
    project = request(workspace, {"title": "Online research fixture"})
    other = request(workspace, {"title": "Different project"})
    route, other_route = [workspace + "/" + item["id"] for item in (project, other)]
    query = {"requirement": "Find research on laminate strength", "scope": "all", **_MODEL_CHOICE}

    start = len(chosen_calls)
    result = request(route + "/research/search", query)
    assert len(chosen_calls) == start + 2
    assert all(body["model"] == "fixture-research" for _, body in chosen_calls[start:])
    assert result["queries"] == ["laminate strength"]
    assert not result["warnings"]
    rows = {item["provider"]: item for item in result["items"]}
    assert set(rows) == {"crossref", "wikimedia"}
    article, wiki = rows["crossref"], rows["wikimedia"]
    assert article["url"] == "https://doi.org/10.5555/formalex.fixture" and article["year"] == 2022
    assert article["excerpt"] == "Verified fixture abstract."
    assert wiki["url"] == "https://en.wikipedia.org/?curid=420001"
    assert wiki["excerpt"] == "A short excerpt."
    assert request(route)["sources"] == []

    action = {"token": result["token"], "ids": [article["id"]], "destination": "project"}
    request(other_route + "/research/import", action, expected=409)
    request(route + "/research/import", {**action, "ids": ["invented-source"]}, expected=400)
    saved = request(route + "/research/import", action)
    assert saved["added"] == 1 and saved["skipped"] == 0
    record, = saved["project"]["sources"]
    assert record["url"] == article["url"] and record["provider"] == "crossref"
    assert record["year"] == 2022 and article["excerpt"] in record["text"]
    assert wiki["title"] not in record["text"]
    request(route + "/research/import", action, expected=409)

    refreshed = request(route + "/research/search", query)
    repeated = request(route + "/research/import", {**action, "token": refreshed["token"]})
    assert repeated["added"] == 0 and repeated["skipped"] == 1
    assert len(request(route)["sources"]) == 1

    pending_vault = request(route + "/research/search", query)
    vault = {"token": pending_vault["token"], "ids": [wiki["id"]], "destination": "vault"}
    request(route + "/research/import", vault, expected=403)
    request("/api/knowledge/initialize", {"password": _VAULT_PASSWORD})
    inserted = request(route + "/research/import", vault)
    assert inserted["added"] == 1 and inserted["skipped"] == 0
    assert len(request(route)["sources"]) == 1
    stored, = request("/api/knowledge")["entries"]
    document = request("/api/knowledge/item?id=" + stored["id"])["node"]
    assert wiki["url"] in document["content"] and wiki["excerpt"] in document["content"]
    database, = list(directory.rglob("knowledge.sqlite3"))
    encrypted = database.read_bytes()
    assert wiki["excerpt"].encode() not in encrypted and wiki["url"].encode() not in encrypted

    fresh = request(route + "/research/search", query)
    request("/api/accounts", {"action": "create", "name": "Other research account"})
    request(route + "/research/import", {**action, "token": fresh["token"]}, expected=404)
    foreign = request(workspace, {"title": "Different account project"})
    foreign_route = workspace + "/" + foreign["id"]
    request(foreign_route + "/research/import", {**action, "token": fresh["token"]}, expected=409)
    assert request(foreign_route)["sources"] == []
    request("/api/accounts", {"action": "switch", "id": account})
    assert not request("/api/knowledge")["unlocked"]
    assert len(request(route)["sources"]) == 1


def exercise_online_import(request, directory):
    """Use real handler/models with only the external metadata fetch mocked."""
    with patch("backend.research._fetch_json", side_effect=_public_provider), _account(
            request, "Online source import fixture") as account:
        with mock_model(_fixture_model) as default, mock_model(_fixture_model) as chosen:
            _providers(request, default[0], chosen[0])
            _test_online_import(request, directory, chosen[1], account)
            assert not default[1]
    print("PASS public search query, vetted URLs, approval, deduplication, and encrypted vault import")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="FormaLex research ", ignore_cleanup_errors=os.name == "nt") as temp:
        directory = Path(temp)
        with _source_application(directory) as request:
            exercise_research(request)
            exercise_online_import(request, directory)
