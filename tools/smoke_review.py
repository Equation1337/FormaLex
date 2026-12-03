"""Exercise review comparisons and partial historical replacements over HTTP."""

import base64
import os
import tempfile
from pathlib import Path

from smoke import local_app
from smoke_word import AMOUNT, CLIENT, DATE, PLAN, check_layout, fixture_package, head


def comparison(request, route, baseline=None):
    query = "" if baseline is None else f"?base={baseline}"
    return request(route + "/review" + query)


def selected_part(review, old, new):
    matches = [part for part in review["parts"] if old in part["before"] and new in part["after"]]
    assert len(matches) == 1, review["parts"]
    part = matches[0]
    assert part["label"] and part["id"]
    return part


def replace_part(request, route, review, part, *, expected=200, expected_version=None):
    return request(route + "/review/apply", {
        "version_id": review["base_version"],
        "part_id": part["id"],
        "expected_version": review["current_version"] if expected_version is None else expected_version,
    }, expected=expected)


def write_draft(request, route, project, label, body):
    return request(route + "/draft", {
        "expected_version": head(project) if project["versions"] else "",
        "label": label,
        "content": body,
    })


def exercise_markdown_review(request):
    project = request("/api/projects", {"title": "Markdown editorial review test"})
    route = "/api/projects/" + project["id"]
    assert not comparison(request, route)["parts"]

    old_method = "範例 A：逐批記錄。"
    middle_method = "範例 B：異步記錄。"
    new_method = "範例 C：於驗收日統一記錄。"
    old_scope = "Shenzhen pilot only."
    new_scope = "Shenzhen and Guangzhou rollout."
    previous = (
        "# Field report\n\n"
        "Lead with approved material.\n\n"
        "## Scope\n\n" + old_scope + "\n\n"
        "## Method\n\n" + old_method + "\n\n"
        "Only this supporting paragraph stays as entered.\n\n"
        "## Log\n\n"
        "```md\n## Method\nPreserve this line.\n```\n\n"
        "> This exact quote stays in place.\n"
    )
    first = write_draft(request, route, project, "V1", previous)
    assert not comparison(request, route)["parts"]

    middle = previous.replace(old_method, middle_method)
    second = write_draft(request, route, first, "V2", middle)
    current = middle.replace(old_scope, new_scope).replace(middle_method, new_method)
    third = write_draft(request, route, second, "V3", current)
    latest = head(third)
    default = comparison(request, route)
    assert default["base_version"] == head(second) and default["current_version"] == latest
    assert selected_part(default, middle_method, new_method)["change"] == "modified"
    assert not comparison(request, route, latest)["parts"]

    historic = comparison(request, route, head(first))
    method = selected_part(historic, old_method, new_method)
    scope = selected_part(historic, old_scope, new_scope)
    assert method["id"] != scope["id"]
    assert method["kind"] == "markdown" and method["can_apply"]
    assert scope["kind"] == "markdown" and scope["can_apply"]
    replace_part(request, route, historic, method, expected_version=head(second), expected=409)
    assert request(route)["content"] == current

    request(route + "/approve", {"expected_version": latest})
    replaced = replace_part(request, route, historic, method)
    assert replaced["content"] == current.replace(new_method, old_method)
    assert replaced["stage"] == "review" and not replaced.get("approved_version")
    assert len(replaced["versions"]) == len(third["versions"]) + 1
    assert replaced["versions"][-1]["parent"] == latest
    assert replaced["versions"][:-1] == third["versions"]
    request(route + "/export?format=md", expected=409)
    request(route + "/approve", {"expected_version": latest}, expected=409)
    request(route + "/approve", {"expected_version": head(replaced)})
    assert request(route + "/export?format=md").decode("utf-8-sig") == replaced["content"]

    # A stale part cannot be applied again, and archived versions remain readable.
    replace_part(request, route, historic, method, expected=409)
    request(route + "/update", {"archived": True})
    archived = comparison(request, route, head(first))
    scope = selected_part(archived, old_scope, new_scope)
    replace_part(request, route, archived, scope, expected=409)
    assert request(route)["content"] == replaced["content"]
    print("PASS Markdown historical comparison, isolated replacement, archive and approval")


def exercise_insert_delete(request):
    project = request("/api/projects", {"title": "Inserted and removed Markdown paragraphs"})
    route = "/api/projects/" + project["id"]
    fence = "```txt\n## 原样保留\n```\n"
    old_paragraph = "Historic detail kept only in the first version."
    new_paragraph = "A new note added to the current version."
    saved_before = (
        "# Project notes\n\n## Retired detail\n\n" + old_paragraph + "\n\n"
        "## Review notes\n\nKeep this note byte-for-byte.\n\n## Appendix\n\n" + fence
    )
    saved_after = (
        "# Project notes\n\n## Review notes\n\nKeep this note byte-for-byte.\n\n"
        + new_paragraph + "\n\n## Appendix\n\n" + fence
    )
    first = write_draft(request, route, project, "Original notes", saved_before)
    second = write_draft(request, route, first, "Updated notes", saved_after)
    historic = comparison(request, route, head(first))
    assert historic["current_version"] == head(second)
    retired = selected_part(historic, old_paragraph, "")
    added = selected_part(historic, "", new_paragraph)
    assert retired["change"] == "removed" and added["change"] == "added"
    assert retired["can_apply"] and added["can_apply"] and retired["id"] != added["id"]

    restored = replace_part(request, route, historic, retired)
    assert restored["content"] == saved_before.replace(
        "## Appendix", new_paragraph + "\n\n## Appendix", 1
    )
    historic = comparison(request, route, head(first))
    added = selected_part(historic, "", new_paragraph)
    restored = replace_part(request, route, historic, added)
    assert restored["content"] == saved_before
    print("PASS independent restoration of deleted sections and removal of inserted text")


def exercise_word_review(request):
    source_docx = fixture_package()
    template = request("/api/word/templates/import", {
        "name": "Review projection template",
        "filename": "review-layout.docx",
        "data": base64.b64encode(source_docx).decode("ascii"),
    })["item"]
    kinds = {CLIENT: "short", DATE: "date", AMOUNT: "amount", PLAN: "paragraph"}
    fields = [{**field, "kind": kinds[field["key"]], "required": True} for field in template["fields"]]
    request("/api/word/templates/save", {"id": template["id"], "name": template["name"], "fields": fields})
    project = request("/api/projects", {"title": "Word editorial review test", "word_template_id": template["id"]})
    route = "/api/projects/" + project["id"]

    def fields_at(previous, changes):
        return request(route + "/word-fields", {"expected_version": head(previous), "changes": changes})

    old_plan = "Freeze the dispatch schedule after the second meeting."
    new_plan = "Freeze the dispatch schedule after field verification."
    old_source = {"ref": "S1", "name": "Meeting notes", "excerpt": old_plan}
    new_source = {"ref": "S2", "name": "Field verification", "excerpt": new_plan}
    first = fields_at(project, {
        CLIENT: {"value": "Device & Supply", "status": "confirmed"},
        DATE: {"value": "2026-12-20", "status": "confirmed"},
        AMOUNT: {"value": "1800.00", "status": "confirmed"},
        PLAN: {"value": old_plan, "status": "confirmed", "source": old_source},
    })
    second = fields_at(first, {PLAN: {"value": new_plan, "status": "review", "source": new_source}})
    third = fields_at(second, {
        AMOUNT: {"value": "2500.00", "status": "confirmed"},
        PLAN: {"status": "confirmed"},
    })
    latest = head(third)
    request(route + "/approve", {"expected_version": latest})
    default = comparison(request, route)
    assert default["base_version"] == head(second) and default["current_version"] == latest
    status_change = next(part for part in default["parts"] if part["id"] == PLAN)
    assert status_change["change"] == "review" and not status_change["can_apply"]
    assert status_change["before_status"] == "review" and status_change["after_status"] == "confirmed"
    assert not comparison(request, route, latest)["parts"]

    historic = comparison(request, route, head(first))
    plan = selected_part(historic, old_plan, new_plan)
    assert plan["id"] == PLAN and plan["kind"] == "word" and plan["change"] == "modified" and plan["can_apply"]
    assert plan["before_source"] == old_source and plan["after_source"] == new_source
    amount = selected_part(historic, "1800.00", "2500.00")
    assert amount["id"] == AMOUNT and amount["can_apply"]
    replace_part(request, route, historic, plan, expected_version=head(second), expected=409)

    replaced = replace_part(request, route, historic, plan)
    expected = {**third["word_fields"], PLAN: {"value": old_plan, "source": old_source, "status": "review"}}
    assert replaced["word_fields"] == expected
    assert replaced["stage"] == "review" and not replaced.get("approved_version")
    assert replaced["versions"][:-1] == third["versions"]
    assert replaced["versions"][-1]["parent"] == latest
    assert replaced["versions"][-1]["word_fields"] == expected
    request(route + "/approve", {"expected_version": head(replaced)}, expected=409)
    request(route + "/export?format=docx", expected=409)

    checked = fields_at(replaced, {PLAN: {"status": "confirmed"}})
    request(route + "/approve", {"expected_version": head(checked)})
    check_layout(source_docx, request(route + "/export?format=docx"), "Device & Supply", old_plan,
                 "2026-12-20", "2500.00")
    print("PASS Word field comparison, provenance, selective restoration and reconfirmation")


def exercise_review(request):
    original_account = request("/api/settings")["account"]["id"]
    request("/api/accounts", {"action": "create", "name": "Version review fixture"})
    try:
        exercise_markdown_review(request)
        exercise_insert_delete(request)
        exercise_word_review(request)
    finally:
        request("/api/accounts", {"action": "switch", "id": original_account})


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="FormaLex version review ", ignore_cleanup_errors=os.name == "nt") as temp:
        with local_app(Path(temp)) as request:
            exercise_review(request)
