import os
import sys
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from cloud_conscience import checks  # noqa: E402,F401
from cloud_conscience.checks.finops import budget_findings, client_vpn_monthly, top_movers  # noqa: E402
from cloud_conscience.checks.wellarchitected import (  # noqa: E402
    is_previous_gen, is_x86_only_family, open_ingress, parse_credential_report)
from cloud_conscience.config import Config  # noqa: E402
from cloud_conscience.context import Context  # noqa: E402
from cloud_conscience.diff import compare, saved_per_month  # noqa: E402
from cloud_conscience.llm import extract_text, summarize  # noqa: E402
from cloud_conscience.models import Finding, severity_for_cost  # noqa: E402
from cloud_conscience.registry import REGISTRY, Check  # noqa: E402
from cloud_conscience.report import fallback_summary, render  # noqa: E402
from cloud_conscience.runner import run_all  # noqa: E402
from cloud_conscience.sanitize import redact  # noqa: E402


def finding(sev="low", usd=0.0, lens="finops", title="t"):
    return Finding("X-1", lens, "cost-optimization", sev, title, "r-1", "us-east-1", usd, "d", "fix it")


class RankingTests(unittest.TestCase):
    def test_critical_security_outranks_small_leak(self):
        self.assertGreater(finding("critical", 0).score(), finding("low", 5).score())

    def test_big_dollars_outrank_medium_severity(self):
        self.assertGreater(finding("medium", 118).score(), finding("high", 0).score())

    def test_severity_for_cost_buckets(self):
        self.assertEqual([severity_for_cost(x) for x in (1, 10, 50)], ["low", "medium", "high"])


class RegistryTests(unittest.TestCase):
    def test_about_thirty_checks_with_unique_ids_and_valid_lens(self):
        ids = [c.id for c in REGISTRY]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(ids), 25)
        self.assertTrue({c.lens for c in REGISTRY} <= {"finops", "ops", "well-architected"})
        self.assertTrue({c.scope for c in REGISTRY} <= {"regional", "global"})


class RunnerTests(unittest.TestCase):
    def test_failing_check_is_isolated_and_reported(self):
        def boom(ctx, region):
            raise RuntimeError("AccessDenied-ish")

        def ok(ctx, region):
            return [finding("high", 100)]

        checks_ = [Check("T-1", "finops", "p", "regional", boom), Check("T-2", "finops", "p", "regional", ok)]
        findings, errors, executed = run_all(Context(), ["us-east-1", "eu-west-1"], checks_)
        self.assertEqual(len(findings), 2)  # ok ran in both regions
        self.assertEqual(len(errors), 2)  # boom failed in both regions
        self.assertEqual(executed, 2)

    def test_global_check_runs_once(self):
        calls = []
        c = Check("T-3", "ops", "p", "global", lambda ctx, r: calls.append(r) or [])
        run_all(Context(), ["a", "b", "c"], [c])
        self.assertEqual(calls, ["global"])

    def test_out_of_time_skips_instead_of_running(self):
        ctx = Context(deadline=0)  # long past
        c = Check("T-4", "ops", "p", "global", lambda ctx, r: [finding()])
        findings, errors, _ = run_all(ctx, ["a"], [c])
        self.assertEqual((len(findings), len(errors)), (0, 1))


class FinopsTests(unittest.TestCase):
    def test_top_movers_flags_new_and_growing_services(self):
        prev = {"QuickSight": 118.0, "EC2": 5.0}
        cur = {"QuickSight": 4.0, "EC2": 53.0, "Resilience Hub": 40.0}
        names = [m[0] for m in top_movers(prev, cur, 30, 16)]
        self.assertIn("EC2", names)
        self.assertIn("Resilience Hub", names)
        self.assertNotIn("QuickSight", names)

    def test_client_vpn_cost_matches_the_november_line(self):
        # AWS FinOps Agent saw 738 hours = $73.79 for one association in November.
        self.assertAlmostEqual(client_vpn_monthly(1) * 738 / 730, 73.8, places=1)
        self.assertEqual(client_vpn_monthly(0), 0)

    def test_budget_none_is_high(self):
        self.assertEqual(budget_findings([])[0].severity, "high")

    def test_budget_over_80_percent(self):
        b = {"BudgetName": "B", "BudgetLimit": {"Amount": "400"},
             "CalculatedSpend": {"ActualSpend": {"Amount": "340"}, "ForecastedSpend": {"Amount": "420"}}}
        self.assertIn("85%", budget_findings([b])[0].title)

    def test_budget_forecast_overspend(self):
        b = {"BudgetName": "B", "BudgetLimit": {"Amount": "400"},
             "CalculatedSpend": {"ActualSpend": {"Amount": "100"}, "ForecastedSpend": {"Amount": "450"}}}
        self.assertEqual(budget_findings([b])[0].severity, "medium")

    def test_budget_healthy_has_no_finding(self):
        b = {"BudgetName": "B", "BudgetLimit": {"Amount": "400"},
             "CalculatedSpend": {"ActualSpend": {"Amount": "100"}, "ForecastedSpend": {"Amount": "200"}}}
        self.assertEqual(budget_findings([b]), [])


class WellArchitectedTests(unittest.TestCase):
    def test_open_ingress_detects_ssh_and_rdp_and_all(self):
        world = [{"CidrIp": "0.0.0.0/0"}]
        self.assertEqual(open_ingress({"IpPermissions": [{"IpProtocol": "tcp", "FromPort": 22, "ToPort": 22, "IpRanges": world}]}), ["SSH"])
        self.assertEqual(open_ingress({"IpPermissions": [{"IpProtocol": "tcp", "FromPort": 3380, "ToPort": 3400, "IpRanges": world}]}), ["RDP"])
        self.assertEqual(open_ingress({"IpPermissions": [{"IpProtocol": "-1", "IpRanges": world}]}), ["all traffic"])

    def test_open_ingress_ignores_private_and_web_ports(self):
        self.assertEqual(open_ingress({"IpPermissions": [{"IpProtocol": "tcp", "FromPort": 22, "ToPort": 22, "IpRanges": [{"CidrIp": "10.0.0.0/8"}]}]}), [])
        self.assertEqual(open_ingress({"IpPermissions": [{"IpProtocol": "tcp", "FromPort": 443, "ToPort": 443, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]}]}), [])

    def test_credential_report_parsing(self):
        csv_text = (
            "user,password_enabled,mfa_active,access_key_1_active,access_key_1_last_rotated,access_key_2_active,access_key_2_last_rotated\n"
            "<root_account>,not_supported,false,false,N/A,false,N/A\n"
            "alice,true,false,true,2025-01-01T00:00:00+00:00,false,N/A\n"
            "bob,true,true,true,2026-12-01T00:00:00+00:00,false,N/A\n")
        issues = parse_credential_report(csv_text, now=datetime(2026, 12, 17, tzinfo=timezone.utc))
        self.assertIn(("alice", "console-no-mfa"), issues)
        self.assertTrue(any(u == "alice" and i.startswith("old-key") for u, i in issues))
        self.assertFalse(any(u == "bob" for u, _ in issues))
        self.assertFalse(any(u == "<root_account>" for u, _ in issues))

    def test_instance_family_helpers(self):
        self.assertTrue(is_previous_gen("t2.micro"))
        self.assertFalse(is_previous_gen("t3.micro"))
        self.assertTrue(is_x86_only_family("m5.large"))
        self.assertFalse(is_x86_only_family("m7g.large"))


class ReportTests(unittest.TestCase):
    META = {"date": "2026-12-17", "account_tail": "6017", "regions": ["us-east-1"], "checks_run": 3}

    def test_render_without_llm_uses_template_and_lists_errors(self):
        from cloud_conscience.models import CheckError
        md = render([finding("high", 120, title="QuickSight")], [CheckError("FIN-009", "global", "AccessDenied: x")],
                    self.META, None, "disabled")
        self.assertIn("QuickSight", md)
        self.assertIn("template (disabled)", md)
        self.assertIn("checks that could not run", md)
        self.assertNotIn("999988887777", md)

    def test_fallback_summary_empty(self):
        self.assertIn("No findings", fallback_summary([]))


class LlmTests(unittest.TestCase):
    def test_disabled_without_model(self):
        cfg = Config(regions=["us-east-1"], enable_llm=True, model_id="")
        self.assertEqual(summarize([finding()], cfg, Context())[0], None)

    def test_model_failure_degrades_gracefully(self):
        class Boom:
            def converse(self, **kw):
                raise RuntimeError("AccessDeniedException")

        ctx = Context()
        ctx._clients[("bedrock-runtime", "us-east-1")] = Boom()
        cfg = Config(regions=["us-east-1"], enable_llm=True, model_id="m")
        text, status = summarize([finding()], cfg, ctx)
        self.assertIsNone(text)
        self.assertTrue(status.startswith("unavailable"))

    def test_success_returns_text_and_usage(self):
        class Fake:
            def converse(self, **kw):
                assert kw["inferenceConfig"]["maxTokens"] == 2500
                return {"output": {"message": {"content": [{"text": "hello"}]}}, "usage": {"inputTokens": 10, "outputTokens": 5}}

        ctx = Context()
        ctx._clients[("bedrock-runtime", "us-east-1")] = Fake()
        text, status = summarize([finding()], Config(regions=["us-east-1"], model_id="m"), ctx)
        self.assertEqual(text, "hello")
        self.assertIn("in=10 out=5", status)


class DiffTests(unittest.TestCase):
    @staticmethod
    def f(cid, res, usd=0.0, region="us-east-1"):
        return {"check_id": cid, "resource": res, "region": region, "title": "t", "est_monthly_usd": usd, "score": usd}

    def test_no_history_means_no_diff(self):
        self.assertIsNone(compare(None, [self.f("A", "r1")]))

    def test_new_resolved_unchanged(self):
        prev = [self.f("A", "r1", 10), self.f("A", "r2", 30), self.f("B", "r3")]
        cur = [self.f("A", "r1", 10), self.f("C", "r9", 5)]
        d = compare(prev, cur)
        self.assertEqual([x["resource"] for x in d["new"]], ["r9"])
        self.assertEqual([x["resource"] for x in d["resolved"]], ["r2", "r3"])  # biggest first
        self.assertEqual(d["unchanged"], 1)
        self.assertEqual(saved_per_month(d), 30.0)

    def test_same_resource_in_another_region_is_a_different_finding(self):
        d = compare([self.f("A", "r1", region="eu-west-1")], [self.f("A", "r1", region="us-east-1")])
        self.assertEqual((len(d["new"]), len(d["resolved"])), (1, 1))

    def test_report_shows_diff_and_first_run_note(self):
        meta = {"date": "2026-12-18", "account_tail": "0000", "regions": ["us-east-1"], "checks_run": 1}
        md = render([], [], meta, None, "disabled", diff=None, with_diff=True)
        self.assertIn("nothing to compare yet", md)
        d = compare([self.f("A", "gone", 12)], [])
        md = render([], [], meta, None, "disabled", diff=d, with_diff=True)
        self.assertIn("1 resolved", md)
        self.assertIn("$12.00/month", md)
        self.assertNotIn("Since last run", render([], [], meta, None, "disabled"))


class ExtractTextTests(unittest.TestCase):
    def test_skips_reasoning_block_before_text(self):
        resp = {"output": {"message": {"content": [{"reasoningContent": {"reasoningText": {"text": "thinking"}}}, {"text": "Answer."}]}}}
        self.assertEqual(extract_text(resp), "Answer.")

    def test_joins_multiple_text_blocks(self):
        resp = {"output": {"message": {"content": [{"text": "One. "}, {"text": "Two."}]}}}
        self.assertEqual(extract_text(resp), "One. Two.")

    def test_no_text_raises_so_the_report_falls_back(self):
        resp = {"output": {"message": {"content": [{"reasoningContent": {}}]}}}
        with self.assertRaises(ValueError):
            extract_text(resp)


class SanitizeTests(unittest.TestCase):
    def test_redacts_account_ids_emails_ips(self):
        raw = "acct 999988887777 mail jane.doe@corp-example.com vol-0123456789abcdef0 ip 10.1.2.3 arn:aws:iam::999988887777:role/x"
        out = redact(raw)
        for secret in ("999988887777", "corp-example", "0123456789abcdef0", "10.1.2.3"):
            self.assertNotIn(secret, out)
        self.assertIn("vol-xxxx", out)

    def test_custom_names_masked(self):
        self.assertNotIn("Acme", redact("Acme-prod", ["Acme"]))


class ConfigTests(unittest.TestCase):
    def test_kill_switch_and_regions_from_env(self):
        os.environ.update({"REGIONS": "us-east-1, eu-west-1", "ENABLED": "false"})
        try:
            cfg = Config.from_env()
        finally:
            del os.environ["REGIONS"], os.environ["ENABLED"]
        self.assertEqual(cfg.regions, ["us-east-1", "eu-west-1"])
        self.assertFalse(cfg.enabled)


if __name__ == "__main__":
    unittest.main()
