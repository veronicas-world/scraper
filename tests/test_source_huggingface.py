"""Offline fixture tests for the Hugging Face Hub adapter. No network, no database."""
import json
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from scrapers.sources import huggingface
from scrapers.sources.registry import (
    CONTRACT_VERSION, SourceBudget, SourceResponse, execute_source_plan, register_adapter,
)
from tests.test_source_contract import assert_adapter_conforms

register_adapter(huggingface.SPEC, huggingface.collect, huggingface.plan_jobs)

MODEL_ROW = {"id": "mit-han-lab/dc-ae-f32c32-sana-1.0-diffusers", "author": "mit-han-lab",
             "private": False, "disabled": False, "gated": False,
             "createdAt": "2024-12-05T11:34:09.000Z", "lastModified": "2025-01-06T14:55:50.000Z",
             "downloads": 6263, "likes": 17,
             "tags": ["diffusers", "safetensors", "arxiv:2410.10733", "license:apache-2.0", "region:us"],
             "pipeline_tag": "text-to-image"}
MODEL_ROW_B = {"id": "mit-han-lab/tiny-model", "author": "mit-han-lab", "private": False,
               "disabled": False, "gated": "auto", "createdAt": "2023-01-01T00:00:00.000Z",
               "lastModified": "2026-01-02T00:00:00.000Z", "downloads": 100, "likes": 5,
               "tags": ["license:mit"], "pipeline_tag": "feature-extraction"}
DATASET_ROW = {"id": "stanfordnlp/sst2", "author": "stanfordnlp", "private": False,
               "disabled": False, "gated": False, "createdAt": "2022-06-13T14:01:47.000Z",
               "lastModified": "2024-01-04T16:31:07.000Z", "downloads": 57383, "likes": 179,
               "tags": ["license:unknown", "format:parquet"]}
LAB_DATASET_ROW = {"id": "mit-han-lab/llm-compression-data", "author": "mit-han-lab",
                   "private": False, "disabled": False, "gated": False,
                   "createdAt": "2021-05-05T00:00:00.000Z", "lastModified": "2025-12-01T00:00:00.000Z",
                   "downloads": 5000, "likes": 3, "tags": ["license:cc-by-4.0"]}
MODEL_DETAIL = {"id": "openvla/openvla-7b", "author": "openvla", "private": False,
                "disabled": False, "gated": False, "createdAt": "2024-06-10T16:35:59.000Z",
                "lastModified": "2026-02-17T03:43:23.000Z", "downloads": 48055, "likes": 266,
                "sha": "47a0ec7fc4ec123775a391911046cf33cf9ed83f",
                "pipeline_tag": "robotics", "library_name": "transformers",
                "tags": ["transformers", "arxiv:2406.09246", "license:mit",
                         "base_model:org/base-a", "dataset:org/data-a"]}
PAPER = {"id": "2406.09246", "title": "OpenVLA: An Open-Source Vision-Language-Action Model",
         "publishedAt": "2024-06-13T15:46:55.000Z",
         "authors": [{"name": "Moo Jin Kim", "hidden": False,
                      "user": {"user": "moojink", "fullname": "Moo Jin Kim", "type": "user"}},
                     {"name": "Second Author", "hidden": False}],
         "numTotalModels": 33, "numTotalDatasets": 16, "numTotalSpaces": 11,
         "linkedModels": [{"id": "openvla/openvla-7b", "private": False},
                          {"id": "someone/private-thing", "private": True}],
         "linkedDatasets": [{"id": "openvla/openvla-data", "private": False}],
         "githubRepo": "https://github.com/openvla/openvla", "githubStars": 7291}


def multi_repo_fixture(url, **kwargs):
    repo = url.split("/api/models/")[1].split("?")[0]
    return dict(MODEL_DETAIL, id=repo)


def fixture_router(mapping):
    def transport(url, **kwargs):
        for needle, payload in mapping.items():
            if needle in url:
                if isinstance(payload, Exception):
                    raise payload
                return payload
        raise AssertionError("unexpected URL: " + url)
    return transport


def run(jobs, fixture, **kwargs):
    plan = {"jobs": jobs, "max_requests": kwargs.pop("max_requests", 10),
            "max_items": kwargs.pop("max_items", 20)}
    plan.update(kwargs.pop("plan_extra", {}))
    return execute_source_plan(plan, allow_network=True, transport=fixture, **kwargs)


def job(kind, target, **extra):
    return {"source": "huggingface", "person_id": None, "identifier_kind": kind,
            "target": target, **extra}


class PlanJobsTests(unittest.TestCase):
    def test_maps_existing_identifiers_only(self):
        record = {"id": "person-1", "huggingface_username": "moojink",
                  "huggingface_org": "openvla",
                  "huggingface_repos": ["model:openvla/openvla-7b"],
                  "source_urls": ["https://huggingface.co/datasets/stanfordnlp/sst2/tree/main",
                                  "https://huggingface.co/papers/2406.09246",
                                  "https://huggingface.co/docs/hub",
                                  "https://arxiv.org/abs/1810.04805v2",
                                  "https://example.org/huggingface.co/mit-han-lab/x"],
                  "website_url": "https://huggingface.co/mit-han-lab",
                  "papers": [{"arxiv_id": "2406.09246"}]}
        jobs = huggingface.plan_jobs(record)
        got = {(j["identifier_kind"], j["target"]) for j in jobs}
        self.assertEqual(got, {
            ("hf_author", "moojink"), ("hf_author", "openvla"), ("hf_author", "mit-han-lab"),
            ("hf_repo", "model:openvla/openvla-7b"), ("hf_repo", "dataset:stanfordnlp/sst2"),
            ("arxiv_id", "2406.09246"), ("arxiv_id", "1810.04805")})
        self.assertTrue(all(j["person_id"] == "person-1" for j in jobs))
        self.assertTrue(all(j["source"] == "huggingface" for j in jobs))

    def test_rejects_invalid_and_reserved_targets(self):
        record = {"id": None, "huggingface_username": "models",
                  "source_urls": ["https://huggingface.co/", "notaurl",
                                  "https://huggingface.co/bad..name/x",
                                  "https://huggingface.co/settings/profile",
                                  "https://huggingface.co/papers/notanid"]}
        self.assertEqual(huggingface.plan_jobs(record), [])

    def test_deep_repo_page_maps_to_repo(self):
        record = {"id": None, "source_urls": ["https://huggingface.co/a/b/tree/main",
                                              "https://huggingface.co/datasets/c/d/resolve/main/f.json"]}
        got = {(j["identifier_kind"], j["target"]) for j in huggingface.plan_jobs(record)}
        self.assertEqual(got, {("hf_repo", "model:a/b"), ("hf_repo", "dataset:c/d")})

    def test_caps_arxiv_jobs_and_keeps_tracked_entity(self):
        record = {"id": None, "tracked_entity": {"kind": "lab", "id": "lab:csail"},
                  "arxiv_ids": [f"24{m:02d}.00001" for m in range(1, 12)]}
        jobs = huggingface.plan_jobs(record)
        self.assertEqual(len(jobs), huggingface.MAX_ARXIV_JOBS_PER_RECORD)
        self.assertTrue(all(j["tracked_entity"] == {"kind": "lab", "id": "lab:csail"} for j in jobs))
        self.assertEqual(sorted((j["target"] for j in jobs), reverse=True)[0], "2411.00001")

    def test_plan_jobs_is_pure_and_handles_garbage(self):
        self.assertEqual(huggingface.plan_jobs(None), [])
        self.assertEqual(huggingface.plan_jobs({"id": "x", "source_urls": "notalist"}), [])


class AuthorSummaryTests(unittest.TestCase):
    def test_compact_summary_single_fact(self):
        fixture = fixture_router({"/api/models?": [MODEL_ROW_B, MODEL_ROW],
                                  "/api/datasets?": [LAB_DATASET_ROW]})
        result = run([job("hf_author", "mit-han-lab", person_id="person-1")], fixture)
        self.assertEqual(result["status"], "observed")
        self.assertTrue(result["complete"])
        self.assertEqual(result["requests_used"], 2)
        self.assertEqual(len(result["observations"]), 1)
        fact = result["observations"][0]
        self.assertEqual(fact["kind"], "hub_author_summary")
        self.assertEqual(fact["person_id"], "person-1")
        self.assertEqual(fact["source_id"], "author:mit-han-lab")
        self.assertEqual(fact["source_url"], "https://huggingface.co/mit-han-lab")
        data = fact["data"]
        self.assertEqual((data["models"], data["datasets"]), (2, 1))
        self.assertEqual((data["downloads"], data["likes"]), (11363, 25))
        self.assertEqual(data["gated"], 1)
        self.assertEqual(data["first_created"], "2021-05-05")
        self.assertEqual(data["last_modified"], "2026-01-02")
        self.assertEqual([row["id"] for row in data["top"]],
                         ["mit-han-lab/dc-ae-f32c32-sana-1.0-diffusers",
                          "mit-han-lab/llm-compression-data", "mit-han-lab/tiny-model"])
        self.assertEqual(data["top"][0]["arxiv"], ["2410.10733"])
        self.assertEqual(data["top"][0]["downloads"], 6263)
        self.assertNotIn("arxiv", data["top"][1])
        self.assertIn("top3_by_downloads", data["rule"])
        self.assertEqual(data["arxiv_ids"], ["2410.10733"])
        self.assertEqual(sorted(data["licenses"]), ["apache-2.0", "cc-by-4.0", "mit"])
        self.assertFalse(data["models_more"])
        self.assertEqual(result["telemetry"]["returned_facts"], 3)
        self.assertEqual(result["observations"][0]["storage_class"], "linked")

    def test_summary_emitted_only_after_both_lists_succeed(self):
        fixture = fixture_router({"/api/models?": [MODEL_ROW],
                                  "/api/datasets?": SourceResponse({}, {}, 500)})
        result = run([job("hf_author", "mit-han-lab")], fixture)
        self.assertEqual(result["observations"], [])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["cursor"]["next_job"], 0)

    def test_empty_author_emits_nothing(self):
        fixture = fixture_router({"/api/models?": [], "/api/datasets?": []})
        result = run([job("hf_author", "someone-new")], fixture)
        self.assertEqual(result["observations"], [])
        self.assertEqual(result["status"], "empty")
        self.assertTrue(result["complete"])

    def test_window_limited_at_author_window(self):
        rows = [dict(MODEL_ROW, id=f"mit-han-lab/m{i:02d}", downloads=100 - i)
                for i in range(huggingface.AUTHOR_WINDOW)]
        fixture = fixture_router({"/api/models?": rows, "/api/datasets?": []})
        result = run([job("hf_author", "mit-han-lab")], fixture)
        self.assertTrue(result["observations"][0]["data"]["models_more"])
        self.assertEqual(len(result["observations"][0]["data"]["top"]), huggingface.TOP_ARTIFACTS)

    def test_foreign_repo_in_author_list_rejected(self):
        fixture = fixture_router({"/api/models?": [dict(MODEL_ROW, id="other-org/x")],
                                  "/api/datasets?": []})
        result = run([job("hf_author", "mit-han-lab")], fixture)
        self.assertEqual(result["observations"], [])
        self.assertEqual(result["errors"][0]["code"], "identity_mismatch")

    def test_private_repo_rejected(self):
        fixture = fixture_router({"/api/models?": [dict(MODEL_ROW, private=True)],
                                  "/api/datasets?": []})
        result = run([job("hf_author", "mit-han-lab")], fixture)
        self.assertEqual(result["errors"][0]["code"], "unexpected_schema")

    def test_summary_shrinks_under_fact_cap(self):
        long_name = "x" * 60
        rows = [dict(MODEL_ROW, id=f"mit-han-lab/{long_name}{i}", downloads=10_000 - i,
                     tags=[f"arxiv:24{i:02d}.11111", f"arxiv:24{i:02d}.22222", "license:apache-2.0"])
                for i in range(10, 60)]
        fixture = fixture_router({"/api/models?": rows, "/api/datasets?": []})
        result = run([job("hf_author", "mit-han-lab")], fixture)
        self.assertEqual(len(result["observations"]), 1)
        fact = result["observations"][0]
        size = len(json.dumps(fact, ensure_ascii=False, sort_keys=True,
                              separators=(",", ":")).encode())
        self.assertLessEqual(size, huggingface.SPEC.max_fact_bytes)
        self.assertLessEqual(len(fact["data"]["top"]), huggingface.TOP_ARTIFACTS)


class RepoFactTests(unittest.TestCase):
    def test_explicit_repo_fact(self):
        result = run([job("hf_repo", "model:openvla/openvla-7b", person_id="person-9")],
                     fixture_router({"/api/models/openvla/openvla-7b": MODEL_DETAIL}))
        self.assertEqual(result["requests_used"], 1)
        fact = result["observations"][0]
        self.assertEqual(fact["kind"], "hub_artifact")
        self.assertEqual(fact["source_url"], "https://huggingface.co/openvla/openvla-7b")
        data = fact["data"]
        self.assertEqual(data["revision"], "47a0ec7fc4ec123775a391911046cf33cf9ed83f")
        self.assertEqual(data["arxiv_ids"], ["2406.09246"])
        self.assertEqual(data["base_models"], ["org/base-a"])
        self.assertEqual(data["datasets"], ["org/data-a"])
        self.assertEqual(data["license"], "mit")
        self.assertEqual(data["task"], "robotics")
        self.assertEqual(data["library"], "transformers")
        self.assertFalse(data["gated"])

    def test_gated_and_license_recorded_as_facts_not_bypassed(self):
        gated = dict(MODEL_DETAIL, gated="manual", tags=["license:llama2"])
        result = run([job("hf_repo", "model:openvla/openvla-7b")],
                     fixture_router({"/api/models/openvla/openvla-7b": gated}))
        self.assertEqual(result["observations"][0]["data"]["gated"], "manual")
        self.assertEqual(result["observations"][0]["data"]["license"], "llama2")

    def test_404_becomes_unavailable_fact(self):
        fixture = fixture_router({"/api/models/ghost/x": SourceResponse({}, {}, 404)})
        result = run([job("hf_repo", "model:ghost/x")], fixture)
        fact = result["observations"][0]
        self.assertEqual(fact["kind"], "source_unavailable")
        self.assertEqual(fact["data"]["reason"], "not_found")
        self.assertEqual(fact["data"]["http_status"], 404)
        self.assertEqual(result["status"], "observed")

    def test_401_is_unknown_access_never_observed_or_complete(self):
        fixture = fixture_router({"/api/models/ghost/x": SourceResponse({}, {}, 401)})
        result = run([job("hf_repo", "model:ghost/x")], fixture)
        self.assertEqual(result["observations"], [])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["errors"][0]["http_status"], 401)
        self.assertEqual(result["cursor"]["next_job"], 0)
        self.assertFalse(result["source_runs"][0]["complete"])
        self.assertFalse(result["complete"])

    def test_401_does_not_supersede_or_poison_later_success(self):
        calls = []

        def fixture(url, **kwargs):
            calls.append(url)
            if len(calls) == 1:
                return SourceResponse({}, {}, 401)
            return dict(MODEL_DETAIL)

        target = job("hf_repo", "model:openvla/openvla-7b", person_id="p1")
        first = run([target], fixture)
        second = run([target], fixture)
        self.assertEqual(first["observations"], [])
        self.assertEqual(first["errors"][0]["http_status"], 401)
        self.assertEqual(second["observations"][0]["kind"], "hub_artifact")
        self.assertEqual(second["status"], "observed")

    def test_repo_fact_shrinks_long_metadata_deterministically(self):
        long_owner, long_repo = "a" * 90, "b" * 90
        detail = dict(MODEL_DETAIL, id=f"{long_owner}/{long_repo}", author=long_owner,
                      tags=["license:apache-2.0", "arxiv:2406.09246",
                            f"base_model:{'c' * 80}/{'d' * 80}",
                            f"base_model:{'e' * 80}/{'f' * 80}",
                            f"base_model:{'g' * 80}/{'h' * 80}",
                            f"dataset:{'i' * 88}", f"dataset:{'j' * 88}"])
        fixture = fixture_router({"/api/models/": detail})
        first = run([job("hf_repo", f"model:{long_owner}/{long_repo}")], fixture)
        second = run([job("hf_repo", f"model:{long_owner}/{long_repo}")], fixture)
        for result in (first, second):
            self.assertEqual(result["errors"], [])
            self.assertEqual(len(result["observations"]), 1)
            fact = result["observations"][0]
            self.assertEqual(fact["kind"], "hub_artifact")
            self.assertEqual(fact["data"]["repo_id"], f"{long_owner}/{long_repo}")
            size = len(json.dumps(fact, ensure_ascii=False, sort_keys=True,
                                  separators=(",", ":")).encode())
            self.assertLessEqual(size, huggingface.SPEC.max_fact_bytes)
        self.assertEqual(first["observations"][0]["data"], second["observations"][0]["data"])

    def test_paper_shrinks_unicode_title_and_long_linked_ids(self):
        paper = dict(PAPER, title="据" * 160, githubRepo=None,
                     linkedModels=[{"id": f"{'m' * 90}/{c * 90}", "private": False}
                                   for c in "nop"],
                     linkedDatasets=[{"id": f"{'q' * 90}/{c * 90}", "private": False}
                                     for c in "rs"],
                     numTotalModels=3, numTotalDatasets=2)
        fixture = fixture_router({"/api/papers/": paper})
        first = run([job("arxiv_id", "2406.09246")], fixture)
        second = run([job("arxiv_id", "2406.09246")], fixture)
        for result in (first, second):
            self.assertEqual(result["errors"], [])
            self.assertEqual(len(result["observations"]), 1)
            fact = result["observations"][0]
            self.assertEqual(fact["data"]["arxiv_id"], "2406.09246")
            self.assertTrue(fact["data"]["title"])
            size = len(json.dumps(fact, ensure_ascii=False, sort_keys=True,
                                  separators=(",", ":")).encode())
            self.assertLessEqual(size, huggingface.SPEC.max_fact_bytes)
        self.assertEqual(first["observations"][0]["data"], second["observations"][0]["data"])

    def test_structured_title_rejected_before_emit(self):
        for bad_title in ({"authors": [{"name": "X"}], "email": "x@example.invalid"},
                          ["a", "b"], None, 42):
            with self.subTest(title=type(bad_title).__name__):
                payload = dict(PAPER, title=bad_title)
                result = run([job("arxiv_id", "2406.09246")],
                             fixture_router({"/api/papers/": payload}))
                self.assertEqual(result["observations"], [])
                self.assertEqual(result["errors"][0]["code"], "unexpected_schema")
                self.assertNotIn("example.invalid", json.dumps(result["observations"]))

    def test_repo_identity_mismatch_rejected(self):
        result = run([job("hf_repo", "model:openvla/openvla-7b")],
                     fixture_router({"/api/models/openvla/openvla-7b":
                                     dict(MODEL_DETAIL, id="openvla/other")}))
        self.assertEqual(result["errors"][0]["code"], "identity_mismatch")
        self.assertEqual(result["observations"], [])


class PaperFactTests(unittest.TestCase):
    def test_paper_artifact_counts(self):
        result = run([job("arxiv_id", "2406.09246", person_id="person-2")],
                     fixture_router({"/api/papers/2406.09246": PAPER}))
        fact = result["observations"][0]
        self.assertEqual(fact["kind"], "hub_paper_artifacts")
        self.assertEqual(fact["source_url"], "https://huggingface.co/papers/2406.09246")
        data = fact["data"]
        self.assertEqual((data["models"], data["datasets"], data["spaces"]), (33, 16, 11))
        self.assertEqual(data["top_models"], ["openvla/openvla-7b"])
        self.assertEqual(data["top_datasets"], ["openvla/openvla-data"])
        self.assertEqual(data["code_repo"], "openvla/openvla")
        self.assertEqual(data["code_stars"], 7291)
        self.assertEqual(data["published"], "2024-06-13")
        self.assertEqual(data["authors"], 2)
        self.assertEqual(data["authors_with_hub_account"], 1)
        self.assertLessEqual(len(data["title"]), 160)
        blob = json.dumps(fact)
        for forbidden in ("Moo Jin Kim", "moojink", "fullname", "avatar", "email"):
            self.assertNotIn(forbidden, blob)

    def test_paper_404_is_unknown_not_negative(self):
        fixture = fixture_router({"/api/papers/9912.99999": SourceResponse({}, {}, 404)})
        result = run([job("arxiv_id", "9912.99999")], fixture)
        self.assertEqual(result["observations"], [])
        self.assertEqual(result["status"], "empty")
        self.assertTrue(result["complete"])

    def test_paper_identity_and_code_repo_validation(self):
        bad = dict(PAPER, id="other")
        result = run([job("arxiv_id", "2406.09246")],
                     fixture_router({"/api/papers/2406.09246": bad}))
        self.assertEqual(result["errors"][0]["code"], "identity_mismatch")
        for url in ("https://evil.example/x/y", "https://github.com/a/b/c", "javascript:x"):
            payload = dict(PAPER, githubRepo=url, linkedModels=[], linkedDatasets=[],
                           numTotalModels=1, numTotalDatasets=0, numTotalSpaces=0)
            result = run([job("arxiv_id", "2406.09246")],
                         fixture_router({"/api/papers/2406.09246": payload}))
            self.assertIsNone(result["observations"][0]["data"]["code_repo"])
            self.assertIsNone(result["observations"][0]["data"]["code_stars"])

    def test_paper_without_links_emits_nothing(self):
        payload = dict(PAPER, githubRepo=None, linkedModels=[], linkedDatasets=[],
                       numTotalModels=0, numTotalDatasets=0, numTotalSpaces=0)
        result = run([job("arxiv_id", "2406.09246")],
                     fixture_router({"/api/papers/2406.09246": payload}))
        self.assertEqual(result["observations"], [])


class ProtocolTests(unittest.TestCase):
    def test_conforms_to_adapter_contract(self):
        fixture = fixture_router({"/api/models/openvla/openvla-7b": MODEL_DETAIL})
        result = assert_adapter_conforms(self, huggingface,
                                         job("hf_repo", "model:openvla/openvla-7b"), fixture)
        self.assertEqual(result["status"], "observed")
        self.assertEqual(huggingface.SPEC.contract_version, CONTRACT_VERSION)

    def test_no_contacts_and_no_html_in_any_fact(self):
        fixtures = [
            ([job("hf_author", "mit-han-lab")],
             fixture_router({"/api/models?": [MODEL_ROW_B, MODEL_ROW],
                             "/api/datasets?": [LAB_DATASET_ROW]})),
            ([job("hf_repo", "model:openvla/openvla-7b")],
             fixture_router({"/api/models/openvla/openvla-7b": MODEL_DETAIL})),
            ([job("arxiv_id", "2406.09246")], fixture_router({"/api/papers/2406.09246": PAPER})),
        ]
        for jobs, fixture in fixtures:
            result = run(jobs, fixture)
            blob = json.dumps(result["observations"])
            for forbidden in ("email", "phone", "avatar", "fullname", "html", "abstract",
                              "cardData", "siblings", '"summary":'):
                self.assertNotIn(forbidden, blob)

    def test_partial_failure_keeps_valid_facts_and_cursor(self):
        calls = []

        def fixture(url, **kwargs):
            calls.append(url)
            if "/api/models/openvla" in url:
                return MODEL_DETAIL
            return SourceResponse({}, {"Retry-After": "120"}, 429)

        jobs = [job("hf_repo", "model:openvla/openvla-7b"), job("hf_author", "mit-han-lab")]
        result = run(jobs, fixture)
        self.assertEqual(len(result["observations"]), 1)
        self.assertEqual(result["observations"][0]["kind"], "hub_artifact")
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["errors"][0]["http_status"], 429)
        self.assertEqual(result["errors"][0]["retry_after_seconds"], 120)
        self.assertEqual(result["cursor"]["next_job"], 1)
        self.assertNotIn("Retry", json.dumps(result["source_runs"]))

    def test_deadline_between_author_lists_charges_and_emits_nothing(self):
        transport = Mock(return_value=[MODEL_ROW])
        with patch("scrapers.sources.registry.time.time", side_effect=[1, 1, 999, 999, 999]):
            result = run([job("hf_author", "mit-han-lab")], transport,
                         deadline_at=datetime.fromtimestamp(50, timezone.utc))
        self.assertEqual(transport.call_count, 1)
        self.assertEqual(result["requests_used"], 1)
        self.assertEqual(result["observations"], [])
        self.assertEqual(result["errors"][0]["code"], "deadline_reached")
        self.assertEqual(result["cursor"]["next_job"], 0)

    def test_item_budget_bounds_emitted_facts(self):
        jobs = [job("hf_repo", "model:openvla/openvla-7b"),
                job("hf_repo", "model:openvla/openvla-7b-copy"),
                job("hf_repo", "model:openvla/openvla-7b-third")]
        result = run(jobs, multi_repo_fixture, max_items=2)
        self.assertEqual(len(result["observations"]), 2)
        self.assertEqual(result["status"], "bounded")
        self.assertEqual(result["cursor"]["next_job"], 2)

    def test_byte_budget_blocks_mid_run(self):
        fixture = fixture_router({"/api/models/": dict(MODEL_DETAIL)})
        result = run([job("hf_repo", "model:openvla/openvla-7b")], fixture,
                     plan_extra={"max_bytes_per_run": 10})
        self.assertEqual(result["status"], "bounded")
        self.assertEqual(result["observations"], [])
        self.assertEqual(result["bytes_emitted"], 0)

    def test_unlinked_cap_shared_across_jobs(self):
        jobs = [job("hf_repo", f"model:openvla/m{i}") for i in range(7)]
        result = run(jobs, multi_repo_fixture, mode="automatic")
        self.assertTrue(result["persistable"])
        self.assertEqual(len(result["observations"]), huggingface.SPEC.max_unlinked_per_run)
        self.assertEqual(result["status"], "bounded")
        self.assertTrue(all(o["storage_class"] == "unlinked_discovery" for o in result["observations"]))

    def test_lookup_is_ephemeral_and_bounded_by_item_budget_not_persistence_cap(self):
        jobs = [job("hf_repo", f"model:openvla/m{i}") for i in range(7)]
        result = run(jobs, multi_repo_fixture, mode="lookup")
        self.assertFalse(result["persistable"])
        self.assertEqual(result["persistence_mode"], "lookup")
        self.assertEqual(len(result["observations"]), 7)
        self.assertGreater(len(result["observations"]), huggingface.SPEC.max_unlinked_per_run)
        limited = run(jobs, multi_repo_fixture, mode="lookup", max_items=4)
        self.assertFalse(limited["persistable"])
        self.assertEqual(len(limited["observations"]), 4)
        self.assertEqual(limited["status"], "bounded")

    def test_linked_jobs_not_limited_by_unlinked_cap(self):
        jobs = [job("hf_repo", f"model:openvla/m{i}", person_id=f"p{i}") for i in range(7)]
        result = run(jobs, multi_repo_fixture)
        self.assertEqual(len(result["observations"]), 7)
        self.assertTrue(all(o["storage_class"] == "linked" for o in result["observations"]))

    def test_invalid_identifiers_rejected_before_http(self):
        transport = Mock(side_effect=AssertionError("unexpected IO"))
        for kind, target in (("hf_author", "bad..name"), ("hf_author", "models"),
                             ("hf_repo", "space:org/x"), ("hf_repo", "model:justone"),
                             ("arxiv_id", "123"), ("other_kind", "x")):
            with self.subTest(kind=kind, target=target):
                result = run([job(kind, target)], transport)
                transport.assert_not_called()
                self.assertEqual(result["requests_used"], 0)
                self.assertEqual(result["observations"], [])
                self.assertIn(result["errors"][0]["code"],
                              ("invalid_identifier", "unsupported_identifier_kind"))

    def test_urls_never_carry_credentials(self):
        seen = []

        def fixture(url, **kwargs):
            seen.append(url)
            return dict(MODEL_DETAIL)

        run([job("hf_repo", "model:openvla/openvla-7b")], fixture)
        self.assertEqual(len(seen), 1)
        for marker in ("token", "key=", "Bearer", "api_key"):
            self.assertNotIn(marker, seen[0])


if __name__ == "__main__":
    unittest.main()
