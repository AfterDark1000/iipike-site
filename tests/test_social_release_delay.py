import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts.social_release_delay import POLICY, STATE, PLATFORMS, load_policy, load_state, rss_watermark, advance, stamp, DZEN_REQUESTS, load_dzen_requests, dzen_admitted_ids
from scripts.refresh_delayed_rss import refresh

class SocialDelayTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        (self.root/"data").mkdir()
        self.base="2026-12-02T00:00:00Z"
        self.policy={"schema_version":1,"grandfather_through_utc":self.base,
                     "hours":{p:12 for p in PLATFORMS}}
        self.state={"schema_version":1,"admitted_through_utc":{"dzen":self.base,"vk":self.base}}
        self.rows=[{"published_at_utc":self.base},{"published_at_utc":"2026-12-02T01:00:00Z"},
                   {"published_at_utc":"2026-12-02T02:00:00Z"}]
        self.write(POLICY,self.policy); self.write(STATE,self.state)
        self.write(Path("news.json"),self.rows)

    def write(self,path,data):
        (self.root/path).write_text(json.dumps(data),encoding="utf-8")

    def test_boundary_and_independent_delays(self):
        self.policy["hours"]["vk"]=3
        new=advance(self.policy,self.state,self.rows,stamp("2026-12-02T12:59:59Z"))
        self.assertEqual(new["admitted_through_utc"]["dzen"],self.base)
        self.assertEqual(new["admitted_through_utc"]["vk"],self.rows[2]["published_at_utc"])
        new=advance(self.policy,new,self.rows,stamp("2026-12-02T13:00:00Z"))
        self.assertEqual(new["admitted_through_utc"]["dzen"],self.rows[1]["published_at_utc"])
        self.policy["hours"]["dzen"]=48
        self.assertEqual(advance(self.policy,new,self.rows,stamp("2026-12-02T14:00:00Z")),new)
        self.assertEqual(advance(self.policy,new,[],stamp("2026-12-20T00:00:00Z")),new)

    def test_no_due_no_rebuild(self):
        with patch("scripts.refresh_delayed_rss.build_dzen_rss.render_bundle",side_effect=AssertionError("must not rebuild")):
            self.assertFalse(refresh(self.root,now=stamp("2026-12-02T12:59:59Z")))
        self.assertEqual(load_state(self.root,load_policy(self.root)),self.state)

    def test_independent_refresh_and_no_empty_transition(self):
        xml="<rss><channel><item><guid>old</guid></item></channel></rss>"
        for p in ("dzen-rss.xml","vk-rss.xml"):
            (self.root/p).write_text(xml)
        with patch("scripts.refresh_delayed_rss.build_dzen_rss.render_bundle",return_value=("<rss><channel/></rss>",{})), \
             patch("scripts.refresh_delayed_rss.build_vk_rss.render",return_value=(xml,{})):
            with self.assertRaisesRegex(ValueError,"empty"):
                refresh(self.root,now=stamp("2026-12-02T13:00:00Z"))
        self.assertEqual(load_state(self.root,self.policy),self.state)
        with patch("scripts.refresh_delayed_rss.build_dzen_rss.render_bundle",return_value=(xml,{})), \
             patch("scripts.refresh_delayed_rss.build_vk_rss.render",return_value=(xml,{})):
            self.assertTrue(refresh(self.root,now=stamp("2026-12-02T13:00:00Z")))
        self.assertEqual(rss_watermark(self.root,"dzen"),stamp("2026-12-02T01:00:00Z"))
        self.assertEqual((self.root/"dzen-rss.xml").read_text(),xml)

    def test_exact_urgent_admission_never_moves_watermarks_or_admits_neighbors(self):
        self.rows = [
            {"id":"ordinary","url":"articles/ordinary/","published_at_utc":"2026-12-02T01:00:00Z"},
            {"id":"urgent","url":"articles/urgent/","published_at_utc":"2026-12-02T02:00:00Z"},
            {"id":"future","url":"articles/future/","published_at_utc":"2026-12-02T04:00:00Z"},
            {"id":"legacy","url":"articles/legacy/","published_at_utc":"2026-12-02T02:00:00Z","dzen_id":"old"},
        ]
        self.write(Path("news.json"),self.rows)
        self.write(DZEN_REQUESTS,{"schema_version":1,"article_ids":["urgent","future","legacy","absent"]})
        now=stamp("2026-12-02T03:00:00Z")
        self.assertEqual(dzen_admitted_ids(self.root),set())
        xml="<rss><channel><item><guid>old</guid></item></channel></rss>"
        for p in ("dzen-rss.xml","vk-rss.xml"):
            (self.root/p).write_text(xml)
        with patch("scripts.refresh_delayed_rss.build_dzen_rss.render_bundle",return_value=(xml,{})), \
             patch("scripts.refresh_delayed_rss.build_vk_rss.render",return_value=(xml,{})):
            self.assertTrue(refresh(self.root,now=now))
            self.assertFalse(refresh(self.root,now=now))
        new=load_state(self.root,self.policy)
        self.assertEqual(new["admitted_through_utc"],self.state["admitted_through_utc"])
        self.assertEqual(dzen_admitted_ids(self.root),{"urgent"})
        self.assertEqual(advance(self.policy,new,self.rows,now,dzen_requests=[]),new)
        self.write(DZEN_REQUESTS,{"schema_version":1,"article_ids":["../unsafe"]})
        with self.assertRaises(ValueError): load_dzen_requests(self.root)

    def test_policy_missing_with_state_and_bad_hours_rejected(self):
        (self.root/POLICY).unlink()
        with self.assertRaises(ValueError): load_policy(self.root)
        self.policy["hours"]["vk"]=True
        self.write(POLICY,self.policy)
        with self.assertRaises(ValueError): load_policy(self.root)
