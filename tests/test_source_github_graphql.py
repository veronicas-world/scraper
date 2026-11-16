import copy
import unittest
from unittest.mock import patch

from scrapers.sources import github_graphql as gh
from scrapers.sources.registry import SourceError, execute_source_plan, register_adapter

P = "11111111-1111-4111-8111-111111111111"
REPO = {"nameWithOwner": "fixture/demo", "isPrivate": False, "isFork": False,
        "stargazerCount": 4, "releases": {"nodes": [{"publishedAt": "2026-11-01T00:00:00Z"}]}}


class GithubGraphqlTests(unittest.TestCase):
    def setUp(self):
        register_adapter(gh.SPEC, gh.collect, gh.plan_jobs)
        self.job = gh.plan_jobs({"id": P, "github_username": "fixture"})[0]
        self.data = {"data": {"p0": {"login": "fixture", "databaseId": 7,
            "repositories": {"totalCount": 900, "nodes": [REPO]}},
            "rateLimit": {"cost": 1, "limit": 5000, "remaining": 4999}}}

    def run_payload(self, payload, **limits):
        with patch.object(gh, "credential", return_value="fixture-only"):
            return execute_source_plan({"jobs": [self.job], **limits},
                allow_network=True, transport=lambda url, **kw: payload)

    def test_compact_one_summary_for_prolific_person_and_actual_cost(self):
        result = self.run_payload(self.data)
        self.assertEqual(result["status"], "observed")
        self.assertEqual(len(result["observations"]), 1)
        self.assertEqual(result["observations"][0]["data"]["original_repo_count"], 900)
        self.assertEqual(result["telemetry"]["graphql_cost"], 1)
        self.assertEqual(result["telemetry"]["returned_facts"], 2)
        self.assertLess(result["bytes_emitted"], 1024)

    def test_partial_data_retained_but_never_fresh(self):
        data = copy.deepcopy(self.data)
        data["errors"] = [{"type": "INTERNAL", "message": "must-not-copy"}]
        result = self.run_payload(data)
        self.assertEqual(result["status"], "partial")
        self.assertFalse(result["complete"])
        self.assertEqual(result["cursor"]["next_job"], 0)
        self.assertTrue(result["observations"][0]["data"]["partial"])
        self.assertNotIn("must-not-copy", str(result))

    def test_http200_rate_limit_maps_to_safe_effective429(self):
        result = self.run_payload({"data": {"rateLimit": {"cost": 1, "remaining": 0}},
                                   "errors": [{"type": "RATE_LIMITED"}]})
        self.assertEqual(result["errors"][0]["http_status"], 429)
        self.assertEqual(result["errors"][0]["retry_after_seconds"], 60)
        self.assertFalse(result["complete"])

    def test_forks_cannot_earn_original_work_credit(self):
        data = copy.deepcopy(self.data)
        data["data"]["p0"]["repositories"]["nodes"][0]["isFork"] = True
        result = self.run_payload(data)
        self.assertEqual(result["observations"][0]["data"]["top_repos"], [])
        self.assertEqual(result["observations"][0]["data"]["forks_credited"], 0)

    def test_renamed_user_is_not_silently_linked(self):
        data = copy.deepcopy(self.data)
        data["data"]["p0"]["login"] = "different"
        result = self.run_payload(data)
        self.assertEqual(result["observations"], [])
        self.assertFalse(result["complete"])

    def test_no_contact_fields_and_query_bound_by_remaining_bytes(self):
        job = gh.plan_batch([{"id": str(i), "github_username": f"fixture{i}"} for i in range(20)])
        queries = []
        def transport(url, **kwargs):
            queries.append(kwargs["body"]["query"])
            return {"data": {"rateLimit": {"cost": 1}}}
        with patch.object(gh, "credential", return_value="fixture-only"):
            execute_source_plan({"jobs": [job], "max_items": 20, "max_bytes_per_run": 2048},
                                allow_network=True, transport=transport)
        self.assertIn("p0:user", queries[0])
        self.assertNotIn("p1:user", queries[0])
        self.assertNotIn("email", queries[0])
        self.assertNotIn("bio", queries[0])

    def test_explicit_repositories_do_not_expand_user_scope(self):
        job = gh.plan_jobs({"id": P, "github_repos": ["fixture/demo"], "github_username": "ignored"})[0]
        queries = []
        def transport(url, **kwargs):
            queries.append(kwargs["body"]["query"])
            return {"data": {"p0r0": REPO, "rateLimit": {"cost": 1}}}
        with patch.object(gh, "credential", return_value="fixture-only"):
            result = execute_source_plan({"jobs": [job]}, allow_network=True, transport=transport)
        self.assertEqual(result["status"], "observed")
        self.assertNotIn(":user", queries[0])

    def test_actual_query_builder_worst_fanout_user_repo_and_mixed(self):
        # Independent snapshot of the shipped query, not the builder's own
        # fragment. Pins all connection page sizes and nested multiplicities.
        repo_fields = (
            "nameWithOwner isPrivate isFork stargazerCount\n"
            "releases(first:1,orderBy:{field:CREATED_AT,direction:DESC}){\n"
            "nodes{publishedAt} pageInfo{hasNextPage}}")
        for user_count, fetches, nodes in ((20, 60, 101), (0, 40, 81), (10, 50, 91)):
            with self.subTest(user_count=user_count):
                records = [{"id": f"person{i}", **(
                    {"github_username": f"fixture{i}"} if i < user_count else
                    {"github_repos": [f"fixture{i}/demo", f"fixture{i}/other"]})}
                           for i in range(20)]
                job = gh.plan_batch(records)
                original = copy.deepcopy(job)
                built = gh.build_query(job["target"])
                self.assertEqual(built["connection_requests"], fetches)
                self.assertEqual(built["max_nodes"], nodes)
                self.assertEqual(built["point_upper_bound"], 1)
                expected_fields, data = [], {}
                for index, entry in enumerate(job["target"]):
                    if index < user_count:
                        login = entry["target"]
                        expected_fields.append(
                            f'p{index}:user(login:"{login}"){{'
                            "login databaseId repositories(first:2,privacy:PUBLIC,ownerAffiliations:[OWNER],"
                            "isFork:false,orderBy:{field:STARGAZERS,direction:DESC}){"
                            "totalCount nodes{" + repo_fields + "}}}")
                        repos = []
                        for number in range(2):
                            repo = copy.deepcopy(REPO)
                            repo["nameWithOwner"] = f"{login}/repo{number}"
                            repos.append(repo)
                        data[f"p{index}"] = {"login": login, "databaseId": index + 1,
                                             "repositories": {"totalCount": 2, "nodes": repos}}
                    else:
                        for number, name in enumerate(entry["target"]):
                            owner, repository = name.split("/")
                            expected_fields.append(
                                f'p{index}r{number}:repository(owner:"{owner}",name:"{repository}")'
                                "{" + repo_fields + "}")
                            repo = copy.deepcopy(REPO)
                            repo["nameWithOwner"] = name
                            data[f"p{index}r{number}"] = repo
                expected_query = ("query MacondoPublicArtifacts{" + " ".join(expected_fields)
                                  + " rateLimit{cost limit remaining resetAt}}")
                self.assertEqual(built["query"], expected_query)
                data["rateLimit"] = {"cost": 1, "limit": 5000, "remaining": 4999}
                sent = []
                def transport(url, **kwargs):
                    sent.append(kwargs)
                    return {"data": data}
                with patch.object(gh, "credential", return_value="fixture-only"):
                    result = execute_source_plan(
                        {"jobs": [job], "max_items": 20, "max_bytes_per_run": 20 * 2048,
                         "max_requests": 1, "max_graphql_points": built["point_upper_bound"]},
                        allow_network=True, transport=transport)
                self.assertEqual(job, original)
                self.assertEqual(result["status"], "observed", result)
                self.assertEqual(result["items_used"], 20)
                self.assertEqual(result["requests_used"], 1)
                self.assertEqual(len(sent), 1)
                self.assertEqual(sent[0]["method"], "POST")
                self.assertEqual(sent[0]["body"]["query"], expected_query)
                self.assertEqual(result["telemetry"]["graphql_cost"], 1)

    def test_query_builder_rejects_malformed_entries_and_unreviewed_fanout(self):
        valid = [{"person_id": P, "kind": "github_username", "target": "fixture"}]
        for entries in ([], valid * 21, [None],
                        [{"kind": "github_username", "target": 'fixture"){email}'}],
                        [{"kind": "github_repository", "target": ["fixture/demo"] * 3}],
                        [{"kind": "people_search", "target": "fixture"}]):
            with self.subTest(entries=entries), self.assertRaises(SourceError):
                gh.build_query(entries)
        with patch.object(gh, "REPO_FIELDS", gh.REPO_FIELDS.replace("first:1", "first:100")):
            with self.assertRaises(SourceError) as raised:
                gh.build_query(valid)
            self.assertEqual(raised.exception.code, "unsupported_github_query_shape")
        with patch.dict(gh.SPEC.rate_limit, {"repos_per_user": 100}):
            with self.assertRaises(SourceError):
                gh.build_query(valid)


if __name__ == "__main__":
    unittest.main()
