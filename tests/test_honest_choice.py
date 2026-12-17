import unittest
from kevoroom import honest_choice as h
class T(unittest.TestCase):
 def test_motion(self):
  self.assertEqual(h.motion_plan("theme_wipe_circular","dark")["duration_ms"],320)
  self.assertEqual(h.motion_plan("drag_lift_flip","moved",reduced_motion=True)["outcome"],"moved")
  self.assertEqual(h.motion_plan("drag_lift_flip","moved",reduced_motion=True)["duration_ms"],0)
  for n in ("checkmark_verified","odometer","progress_fill"):
   with self.assertRaises(ValueError): h.motion_plan(n,"done",verified="yes")
  with self.assertRaises(ValueError): h.motion_plan("text_decode","x")
  with self.assertRaises(ValueError): h.motion_plan("delete_collapse_undo","x")
  with self.assertRaises(ValueError): h.motion_plan("fan_out","x",content=True)
  self.assertEqual(set(h.DURATIONS.values()),{120,200,320})
  self.assertEqual(h.motion_plan("pill_morph","desk")["properties"],["transform","opacity"])
 def test_picker(self):
  local=h.model_row("Local 4B","Daily tasks","local",est_seconds=40)
  paid=h.model_row("Cloud","Complex tasks","tier_a",est_usd=.04,last_verified="2026-12-17")
  b=h.model_row("Pub","Daily tasks","tier_b",est_usd=.01,last_verified="2026-12-17")
  p=h.picker([local]+[paid]*12,.01); self.assertEqual(len(p["recommended"]),10); self.assertEqual(p["recommended"][1]["relative"],"4x")
  self.assertTrue(h.preflight(paid,.01,"Local 4B")["hard_stop"])
  self.assertIn("because",h.auto_choose([b,local],private=True)["because"])
  self.assertEqual(h.auto_choose([b,local],private=True)["row"]["name"],"Local 4B")
  for f in (lambda:h.model_row("x","y","tier_a",est_usd=1),lambda:h.model_row("x","y","local",est_usd=1,est_seconds=1),
            lambda:h.model_row("x","y","local",est_seconds=float("nan")),lambda:h.model_row("x","y","local",est_seconds=1,available=False)):
   with self.assertRaises(ValueError): f()
 def test_modes_needs(self):
  m=h.mode_state("research",{"video":"not local on this hardware"})
  self.assertTrue(m["chip"]["removable"]); self.assertEqual(m["escape"],"chat")
  with self.assertRaises(ValueError): h.mode_state("video",{"video":"not local"})
  items=h.needs_you([{"kind":"fyi","title":"new"},{"kind":"blocked","title":"old"}])
  self.assertEqual(items[0]["title"],"old")
  with self.assertRaises(ValueError): h.claim_display("t","a","main","w")
  self.assertEqual(h.fastest_healthy([{"name":"ssh","healthy":True,"latency_ms":50},{"name":"lan","healthy":True,"latency_ms":5}])["route"],"lan")
  self.assertIsNone(h.fastest_healthy([{"name":"ssh","healthy":False}])["route"])
  self.assertFalse(h.update_gate(True)["apply"])
  with self.assertRaises(ValueError): h.concurrency(5,0,4)
 def test_spend(self):
  e=h.SpendEnvelope(1); self.assertEqual(e.call("x","2026-12",.5,.6,dry_run=True)["charged"],0)
  e.call("x","2026-12",.5,.6,actual_usd=.55)
  with self.assertRaises(ValueError): e.call("x","2026-12",.4,.5)  # monthly hard stop
  with self.assertRaises(ValueError): e.call("x","2027-01",.7,.6)
  with self.assertRaises(ValueError): e.call("x","2027-01",.1,.2,actual_usd=.3)
  self.assertFalse(h.free_tier_check({})["adopt"])
  s=h.subscription_stack([{"name":"A","job":"chat","monthly_usd":20},{"name":"B","job":"Chat","monthly_usd":10}])
  self.assertEqual(s["annual_usd"],360); self.assertIn("chat",s["overlaps"])
 def test_thread_etc(self):
  self.assertIn("us only",h.thread_entry("private_note","n","kevo")["visible_to"])
  self.assertEqual(len(h.unattended([{"status":"ready"},{"owner":"a"}])),1)
  with self.assertRaises(ValueError): h.briefing_receipts({},[],[])
  f=h.sort_findings([h.audit_finding("low","a",9,"fix",["x"]),h.audit_finding("critical","b",1,"fix",["y"])])
  self.assertEqual(f[0]["severity"],"critical")
  self.assertEqual(h.parent_child_board([{"title":"P","children":[{"title":"c","type":"milestone","status":"on hold"}]}])["columns"][0]["cards"][0]["status"],"on hold")
  self.assertTrue(all(not x["fits"] for x in h.hardware_examples()))
if __name__=="__main__": unittest.main()
