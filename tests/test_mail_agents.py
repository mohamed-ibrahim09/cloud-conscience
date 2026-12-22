import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from cloud_conscience import agents, mail  # noqa: E402
from cloud_conscience.models import Finding  # noqa: E402

META = {"date": "2026-12-22", "account_tail": "0000", "regions": ["us-east-1"], "checks_run": 3}


def f(check, sev, usd=0.0, lens="finops", title="t", res="r-1", region="us-east-1", detail="", fix="do it"):
    return Finding(check, lens, "p", sev, title, res, region, usd, detail, fix)


ROWS = [f("SEC-001", "critical", lens="well-architected", title="Root account has no MFA", res="root", region="global"),
        f("FIN-014", "high", 95.69, title="Cost climbing: x", res="Amazon Elastic Compute Cloud - Compute", region="global",
          detail="Running now: lab-a (i-0abc1234, t3.medium, x); lab-b (i-0def5678, t3.medium, x)."),
        f("FIN-002", "low", 3.65, title="Idle <ip>", res="203.0.113.10"),
        f("SUS-001", "info", title="x86", res="i-1")]


class MailTests(unittest.TestCase):
    def test_security_first_and_info_is_not_an_action(self):
        first, rest = mail.split_rows(ROWS)
        self.assertEqual([x.check_id for x in first], ["SEC-001", "FIN-014", "FIN-002"])
        self.assertEqual([x.check_id for x in rest], ["SUS-001"])

    def test_rising_cost_reads_like_a_sentence(self):
        self.assertEqual(mail.title_of(ROWS[1]), "EC2 cost is going up")
        self.assertEqual(mail.where(ROWS[1]), "Running now: lab-a, lab-b")
        self.assertEqual(mail.money(ROWS[1]), "+$96/mo")

    def test_html_escapes_resource_names_and_text_is_short(self):
        page = mail.render_html(ROWS, [], META, "ok", None, ["a <b>"], "s3://x")
        self.assertIn("Idle &lt;ip&gt;", page)
        self.assertNotIn("a <b>", page)
        text = mail.render_text(ROWS, [], META, "ok", None)
        self.assertLess(len(text.splitlines()), 40)

    def test_subject(self):
        self.assertEqual(mail.subject(ROWS, "d"), "AWS weekly check: 2 urgent, $4/mo to review (d)")


class AgentTests(unittest.TestCase):
    def test_context_file_never_carries_security_findings(self):
        text = agents.cost_context(ROWS, "2026-12-22", "lab account")
        self.assertIn("FIN-002", text)
        self.assertIn("lab account", text)
        self.assertNotIn("MFA", text)

    def test_verdicts_good_and_broken(self):
        good = 'x ```verdicts\n[{"check_id":"FIN-002","resource":"r","verdict":"confirmed"},{"verdict":"maybe"}]\n```'
        self.assertEqual([v["verdict"] for v in agents.parse_verdicts(good)], ["confirmed"])
        self.assertEqual(agents.parse_verdicts("```verdicts [oops ```"), [])
        self.assertEqual(agents.parse_verdicts("nothing"), [])

    def test_reads_only_what_the_agent_said(self):
        # same shape as a real journal: a json string that holds json
        block = '```verdicts\n[{"check_id":"FIN-002","resource":"r","verdict":"gone"}]\n```'

        def rec(role, item, kind="message"):
            return {"recordType": kind, "content": json.dumps({"role": role, "content": [item]})}

        self.assertEqual(agents.parse_verdicts(agents.spoken_text(rec("assistant", {"type": "text", "text": block})))[0]["verdict"], "gone")
        self.assertEqual(agents.spoken_text(rec("user", {"text": block})), "")
        self.assertEqual(agents.spoken_text(rec("assistant", {"thinking": block})), "")
        self.assertEqual(agents.spoken_text(rec("assistant", {"text": block}, "observation")), "")
        self.assertEqual(agents.spoken_text({"recordType": "message", "content": "not json"}), "")

    def test_score_and_price(self):
        rows = [{"agent": "FinOps agent", "verdict": "confirmed"}] * 2 + [{"agent": "FinOps agent", "verdict": "wrong"}]
        lines = agents.report_lines(rows, 600)
        self.assertIn("checked 3 findings, 2 confirmed", lines[0])
        self.assertIn("no reviews scored yet", lines[1])
        self.assertIn("10 min, about $4.98", lines[2])


if __name__ == "__main__":
    unittest.main()
