"""Run with python3 -m unittest tests.test_source_contract -v."""
import json
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from scrapers.sources import fake
from scrapers.sources.registry import (
    CONTRACT_VERSION, AdapterSpec, SourceBudget, SourceResponse, execute_source_plan, register_adapter,
)


def assert_adapter_conforms(test, module, job, fixture):
    """Reusable offline conformance helper; fixture(url, **kwargs)->payload."""
    register_adapter(module.SPEC, module.collect, getattr(module, "plan_jobs", None))
    result = execute_source_plan({"jobs": [job], "max_requests": 5, "max_items": 10},
                                 allow_network=True, transport=fixture)
    for key in ("observations", "errors", "source_runs", "cursor", "complete",
                "requests_used", "items_used"):
        test.assertIn(key, result)
    test.assertEqual(result["items_used"], len(result["observations"]))
    test.assertEqual(module.SPEC.contract_version, CONTRACT_VERSION)
    test.assertEqual(result["bytes_emitted"], sum(len(json.dumps(
        row, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())
        for row in result["observations"]))
    for row in result["observations"]:
        test.assertTrue({"source", "source_id", "source_url", "person_id",
                         "observed_at", "kind", "data"} <= row.keys())
        test.assertTrue(row["source_url"].startswith("https://"))
        test.assertNotIn("kind", row["data"])
    return result


class SourceContractTests(unittest.TestCase):
    def setUp(self):
        register_adapter(fake.SPEC, fake.collect, fake.plan_jobs)
        self.job = fake.plan_jobs({"id": None, "fixture_ids": [1]})[0]

    def test_tiny_fake_adapter_conforms(self):
        result = assert_adapter_conforms(self, fake, self.job,
                                         lambda url, **kw: {"id": 1, "title": "Synthetic"})
        self.assertEqual(result["status"], "observed")
        self.assertTrue(result["complete"])
        self.assertEqual(result["requests_used"], 1)

    def test_default_has_no_transport_or_env_access(self):
        transport = Mock(side_effect=AssertionError("unexpected IO"))
        result = execute_source_plan({"jobs": [self.job]}, transport=transport)
        transport.assert_not_called()
        self.assertEqual(result["status"], "planned")

    def test_deadline_before_call_charges_nothing(self):
        transport = Mock()
        with patch("scrapers.sources.registry.time.time", return_value=100):
            result = execute_source_plan({"jobs": [self.job]}, allow_network=True,
                transport=transport, deadline_at=datetime.fromtimestamp(100, timezone.utc))
        transport.assert_not_called()
        self.assertEqual(result["requests_used"], 0)
        self.assertEqual(result["items_used"], 0)
        self.assertEqual(result["errors"][0]["code"], "deadline_reached")

    def test_http_backoff_is_sanitized(self):
        result = execute_source_plan({"jobs": [self.job]}, allow_network=True,
            transport=lambda url, **kw: SourceResponse({}, {"Retry-After": "120",
                                                          "Authorization": "omit"}, 429))
        self.assertEqual(result["errors"][0]["http_status"], 429)
        self.assertEqual(result["errors"][0]["retry_after_seconds"], 120)
        self.assertEqual(result["cursor"]["next_job"], 0)
        self.assertNotIn("omit", str(result))

    def test_policy_budgets_are_not_hardcoded_twenty_fifty(self):
        budget = SourceBudget(30, 60)
        self.assertEqual((budget.max_requests, budget.max_items), (30, 60))

    def test_fact_byte_cap_rejects_large_multibyte_fact(self):
        result = execute_source_plan({"jobs": [self.job]}, allow_network=True,
            transport=lambda url, **kw: {"id": 1, "title": "界" * 1024})
        self.assertEqual(result["errors"][0]["code"], "fact_byte_cap_exceeded")
        self.assertEqual(result["bytes_emitted"], 0)
        self.assertEqual(result["observations"], [])

    def test_unlinked_cap_is_shared_across_jobs(self):
        second = {**self.job, "target": 2}
        result = execute_source_plan({"jobs": [self.job, second]}, allow_network=True,
            transport=lambda url, **kw: {"id": url.rsplit("/", 1)[-1], "title": "Synthetic"},
            mode="automatic")
        self.assertEqual(len(result["observations"]), 1)
        self.assertEqual(result["status"], "bounded")
        self.assertEqual(result["observations"][0]["storage_class"], "unlinked_discovery")
        self.assertFalse(result["complete"])

    def test_byte_budget_blocks_before_emitting_fact(self):
        result = execute_source_plan({"jobs": [self.job], "max_bytes_per_run": 1},
            allow_network=True, transport=lambda url, **kw: {"id": 1, "title": "Synthetic"})
        self.assertEqual(result["status"], "bounded")
        self.assertEqual(result["bytes_emitted"], 0)

    def test_lookup_mode_cannot_be_persisted_implicitly(self):
        result = execute_source_plan({"jobs": [self.job]}, allow_network=True, mode="lookup",
            transport=lambda url, **kw: {"id": 1, "title": "Synthetic"})
        self.assertFalse(result["persistable"])
        self.assertEqual(result["persistence_mode"], "lookup")

    def test_raw_html_rejected_without_emission(self):
        result = execute_source_plan({"jobs": [self.job]}, allow_network=True,
            transport=lambda url, **kw: {"id": 1, "title": "<html>not a fact</html>"})
        self.assertEqual(result["errors"][0]["code"], "raw_html_rejected")
        self.assertEqual(result["bytes_emitted"], 0)


if __name__ == "__main__":
    unittest.main()
