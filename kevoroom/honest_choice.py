"""Honest choice, needs-you and motion vocabulary (Dec 17, 2026 studies).

Mechanisms only from four video studies; original code, no copied UI,
names, assets or code. Pure, local, no network/spend. Core contracts a
UI must obey: motion never launders unverified into done, a picker
shows cost/privacy before choice, modes never trap, the inbox sorts by
who is blocked, and a paid call cannot outrun its envelope. Session
caps already live in :mod:`kevoroom.swarm`; this adds the per-call
envelope. Hardware sizing hub lives in AnF; examples here are the
arithmetic display shape only, not a second hub.
"""
from __future__ import annotations
import math, re

def _num(v,n,lo=0):
    if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<lo:
        raise ValueError(f"{n} must be a finite number >= {lo}")
    return float(v)
def _txt(v,n):
    if not isinstance(v,str) or not v.strip(): raise ValueError(f"{n} required")
    return v.strip()

DURATIONS={"quick":120,"standard":200,"settle":320}
MOTION={
 "theme_wipe_circular":("settle",False,False,"toggle"),
 "odometer":("settle",True,False,"plain settled value"),
 "drag_lift_flip":("standard",False,False,"keyboard reorder"),
 "fan_out":("standard",False,False,"tap or focus, never hover only"),
 "toast_stack_undo":("standard",False,True,"focusable undo button"),
 "swipe_undo":("quick",False,True,"visible button alternative"),
 "checkmark_verified":("settle",True,False,"text status"),
 "carousel_depth":("standard",False,False,"full grid one tap away"),
 "delete_collapse_undo":("standard",False,True,"visible delete + undo"),
 "pill_morph":("settle",False,False,"direct navigation"),
 "progress_fill":("quick",True,False,"text count"),
}
REJECTED_MOTION={"text_decode":"illegible while running, screen-reader hostile; never on reading, Spanish or streamed text",
 "ink_blob_wipe":"paint cost; circular reveal from the toggle gives the meaning",
 "live_blur_carousel":"integrated-GPU cost; dim and scale instead",
 "confetti":"engagement economy, not information"}
def motion_plan(name,outcome,verified=False,reduced_motion=False,undo=False,content=False):
    if name in REJECTED_MOTION: raise ValueError(f"{name} rejected: {REJECTED_MOTION[name]}")
    if name not in MOTION: raise ValueError("unknown motion; name it in the vocabulary first")
    if content: raise ValueError("state changes move, content stays still")
    dur,ver,needs_undo,alt=MOTION[name]
    if ver and verified is not True:
        raise ValueError("unverified success refused: no checkmark, odometer or progress fill for 'model said so'")
    if needs_undo and undo is not True: raise ValueError("destructive/dismissive motion requires undo")
    return {"name":name,"outcome":_txt(outcome,"outcome"),
      "duration_ms":0 if reduced_motion else DURATIONS[dur],
      "properties":["transform","opacity"],"blocks_input":False,
      "reduced_motion":"instant, identical outcome","alternative":alt,
      "announce_once":True,"causal_origin":"touched control"}

COST_BUCKETS={"download_only","your_own_server","pay_as_you_go_key","business_licence","free_local"}
TIERS={"local":"Local, nothing leaves","tier_a":"Tier A, private-ok provider",
 "tier_b":"Tier B, public material only","claude":"Real Claude, hardest work"}
def cost_label(bucket,data_leaves):
    if bucket not in COST_BUCKETS: raise ValueError("unknown cost bucket")
    return {"bucket":bucket,"data_leaves":_txt(data_leaves,"data_leaves")}
def model_row(name,role,tier,est_usd=None,est_seconds=None,last_verified=None,bucket=None,data_leaves=None,available=True,why_unavailable=""):
    if tier not in TIERS: raise ValueError("unknown tier")
    if not available and not str(why_unavailable).strip(): raise ValueError("unavailable needs an honest reason")
    row={"name":_txt(name,"name"),"role":_txt(role,"role"),"tier":tier,"privacy":TIERS[tier],
         "available":bool(available),"why_unavailable":str(why_unavailable).strip(),
         "last_verified":last_verified,"est_seconds":None if est_seconds is None else _num(est_seconds,"est_seconds")}
    if tier=="local":
        if est_usd not in (None,0,0.0): raise ValueError("local is free; show seconds, never a fake price")
        if row["est_seconds"] is None: raise ValueError("local row needs estimated seconds on this machine")
        row.update(est_usd=0.0,display=f"free - ~{row['est_seconds']:g}s on this machine",
                   **cost_label(bucket or "free_local",data_leaves or "nothing"))
    else:
        if est_usd is None: raise ValueError("paid row needs estimated absolute cost, not only a multiplier")
        if not last_verified: raise ValueError("paid row needs last-verified date")
        row["est_usd"]=_num(est_usd,"est_usd"); row.update(cost_label(bucket or "pay_as_you_go_key",data_leaves or "prompt text to the provider"))
        row["display"]=f"~${row['est_usd']:.4f} this task - checked {last_verified}"
    return row
def picker(rows,base_usd):
    base=_num(base_usd,"base_usd",0.0000001); rows=[dict(r) for r in rows]
    for r in rows: r["relative"]="free" if r["est_usd"]==0 else f"{r['est_usd']/base:g}x"
    avail=[r for r in rows if r["available"]]
    return {"recommended":avail[:10],"more":avail[10:]+[r for r in rows if not r["available"]],
            "base_usd":base,"note":"relative is meaningless without the base; absolute shown on every row"}
def preflight(row,cap_usd,fallback):
    cap=_num(cap_usd,"cap_usd")
    if row["est_usd"]>cap:
        return {"allowed":False,"hard_stop":True,"reason":f"~${row['est_usd']:.4f} exceeds cap ${cap:g}",
                "fallback":_txt(fallback,"fallback")}
    return {"allowed":True,"hard_stop":False,"estimate_usd":row["est_usd"]}
def auto_choose(rows,needs="daily",private=True):
    ok=[r for r in rows if r["available"] and not (private and r["tier"]=="tier_b")]
    if not ok: raise ValueError("no available model honours the privacy rule")
    pick=next((r for r in ok if needs.lower() in r["role"].lower()),min(ok,key=lambda r:r["est_usd"]))
    return {"row":pick,"because":f"Auto chose {pick['name']} because it fits '{needs}', "
            f"{pick['privacy'].lower()}, {pick['display']}"}

MODES={"chat":("What are we doing?","Ask anything"),"research":("What should I find out?","Question, with sources wanted"),
 "write":("What are we writing?","Outcome and audience"),"image":("What do you want to create?","Describe the picture"),
 "slides":("What is the talk?","Topic and length"),"video":("What is the video about?","Scene by scene, honestly gated"),
 "webpage":("What should the page do?","Purpose and audience"),"skill":("Use or create a skill","Name the reusable job")}
def mode_state(mode="chat",unavailable=None):
    if mode not in MODES: raise ValueError("unknown mode")
    unavailable=unavailable or {}
    for m,r in unavailable.items(): _txt(r,f"{m} reason")
    if mode in unavailable: raise ValueError(f"{mode} unavailable: {unavailable[mode]}")
    h,p=MODES[mode]
    return {"chip":None if mode=="chat" else {"mode":mode,"removable":True},"heading":h,
      "placeholder":p,"escape":"chat","model_filter":mode,
      "menu":[{"mode":m,"available":m not in unavailable,"reason":unavailable.get(m,"")} for m in MODES]}

SEV={"blocked":0,"approval":1,"decision":2,"review":3,"fyi":4}
def needs_you(items):
    out=[]
    for i in items:
        if i.get("kind") not in SEV: raise ValueError("unknown needs-you kind")
        out.append({**i,"title":_txt(i.get("title"),"title")})
    return sorted(out,key=lambda i:(SEV[i["kind"]],i.get("deadline") or "9999",i["title"]))
def claim_display(task,agent,branch,worktree):
    b=_txt(branch,"branch")
    if b in ("main","master"): raise ValueError("per-task branch required; main is locked")
    return {"task":_txt(task,"task"),"agent":_txt(agent,"agent"),"branch":b,
            "worktree":_txt(worktree,"worktree"),"isolation":"own worktree and branch"}
def fastest_healthy(routes):
    routes=list(routes); ok=[]
    for r in routes:
        if r.get("healthy") is True: ok.append({**r,"latency_ms":_num(r.get("latency_ms"),"latency_ms")})
    status=[{"name":r.get("name"),"healthy":r.get("healthy") is True} for r in routes]
    if not ok: return {"route":None,"routes":status,"status":"no healthy route; say so, do not fake connected"}
    best=min(ok,key=lambda r:r["latency_ms"])
    return {"route":best["name"],"latency_ms":best["latency_ms"],"routes":status}
def update_gate(running_turn,update_ready=True):
    if running_turn: return {"apply":False,"reason":"update never interrupts a running turn; apply at turn end"}
    return {"apply":bool(update_ready),"reason":"idle" if update_ready else "no update"}
def concurrency(running,queued,limit):
    for n,v in (("running",running),("queued",queued),("limit",limit)):
        if isinstance(v,bool) or not isinstance(v,int): raise ValueError(f"{n} integer")
        _num(v,n)
    if limit<1 or running>limit: raise ValueError("running cannot exceed the named hardware limit")
    return {"running":running,"queued":queued,"limit":limit,
            "say":f"{running} of {limit} lanes running on this hardware, {queued} queued - capability, not a paywall"}

class SpendEnvelope:
    """Per-call dry_run + max_cost + ledger + hard monthly stop."""
    def __init__(self,monthly_cap_usd):
        self.cap=_num(monthly_cap_usd,"monthly_cap",0.0000001); self.ledger=[]
    def spent(self,month): return round(sum(e["usd"] for e in self.ledger if e["month"]==month),10)
    def call(self,tool,month,estimate_usd,max_cost_usd,actual_usd=None,dry_run=False):
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])",str(month)): raise ValueError("month YYYY-MM")
        est=_num(estimate_usd,"estimate"); mx=_num(max_cost_usd,"max_cost")
        if est>mx: raise ValueError("estimate exceeds this call's max_cost; refused before running")
        if dry_run: return {"dry_run":True,"would_cost_usd":est,"charged":0.0,"tool":_txt(tool,"tool")}
        if self.spent(month)+mx>self.cap:
            raise ValueError("hard monthly stop: envelope would exceed cap; free local fallback, no silent overspend")
        actual=est if actual_usd is None else _num(actual_usd,"actual")
        if actual>mx: raise ValueError("actual exceeded max_cost; halt and audit, do not quietly ledger it")
        e={"tool":_txt(tool,"tool"),"month":month,"usd":actual,"estimate_usd":est,"max_cost_usd":mx}
        self.ledger.append(e); return {**e,"month_spent_usd":self.spent(month)}
FREE_TIER_TRAPS=("inactivity pause / manual resume","daily or monthly caps",
 "non-commercial terms","zero-credit 'free'","credits expire","card required",
 "trains on prompts","watermark","terms forbid third-party or agent use","export locked in")
def free_tier_check(answers):
    missing=[t for t in FREE_TIER_TRAPS if t not in answers]
    traps=[t for t,v in answers.items() if v is True]
    return {"checked":not missing,"unchecked":missing,"traps":traps,
            "adopt":not missing and not traps,
            "say":"unchecked is not free" if missing else ("traps named; owner decides" if traps else "clear on checked terms")}
def subscription_stack(subs):
    rows=[]; jobs={}
    for s in subs:
        m=_num(s.get("monthly_usd"),"monthly_usd"); job=_txt(s.get("job"),"job").lower()
        rows.append({"name":_txt(s.get("name"),"name"),"job":job,"monthly_usd":m,"annual_usd":round(m*12,2),
                     "replacement":s.get("replacement","UNVERIFIED"),"checked":s.get("checked")})
        jobs.setdefault(job,[]).append(rows[-1]["name"])
    return {"rows":rows,"monthly_usd":round(sum(r["monthly_usd"] for r in rows),2),
      "annual_usd":round(sum(r["annual_usd"] for r in rows),2),
      "overlaps":{j:n for j,n in jobs.items() if len(n)>1},
      "note":"annualised honestly; no affiliate links, replacement limits and checked date required"}

def thread_entry(kind,text,actor):
    if kind not in ("reply","private_note","audit"): raise ValueError("reply, private_note or audit")
    return {"kind":kind,"text":_txt(text,"text"),"actor":_txt(actor,"actor"),
            "visible_to":"room" if kind!="private_note" else "us only, never sent outward","inline":True}
def unattended(tasks):
    return [t for t in tasks if not t.get("owner") and t.get("status") not in ("done","rejected")]
def briefing_receipts(numbers,citations,actions):
    if not numbers or not citations: raise ValueError("briefing needs numbers and citations, not prose alone")
    return {"numbers":dict(numbers),"citations":list(citations),"action_chips":[_txt(a,"action") for a in actions]}
def audit_finding(severity,title,count,fix,affected):
    if severity not in ("critical","high","medium","low"): raise ValueError("severity")
    if not affected: raise ValueError("affected items required")
    return {"severity":severity,"title":_txt(title,"title"),"count":int(_num(count,"count")),
            "how_to_fix":_txt(fix,"fix"),"affected":list(affected)}
def sort_findings(f): return sorted(f,key=lambda x:("critical high medium low".split().index(x["severity"]),-x["count"]))
def parent_child_board(parents):
    cols=[]
    for p in parents:
        cards=[]
        for c in p.get("children",[]):
            st=c.get("status")
            if st not in ("ready","running","blocked","on hold","to be scheduled","done","rejected","UNVERIFIED"):
                raise ValueError("honest status chip required")
            cards.append({"title":_txt(c.get("title"),"title"),"type":_txt(c.get("type"),"type"),"status":st})
        cols.append({"parent":_txt(p.get("title"),"parent"),"cards":cards})
    return {"columns":cols}

def hardware_refusal(name,weights_gb,ram_gb=8.3,kv_gb=0,encoder_gb=0,os_gb=2.0,extra_reason=""):
    total=round(_num(weights_gb,"weights")+_num(kv_gb,"kv")+_num(encoder_gb,"encoder")+_num(os_gb,"os"),2)
    fits=total<=_num(ram_gb,"ram",0.1)
    return {"name":_txt(name,"name"),"needed_gb":total,"ram_gb":ram_gb,"fits":fits,
      "say":(f"{name}: {total:g} GB needed vs {ram_gb:g} GB RAM - "+("fits by arithmetic, device proof still owed" if fits else "does not fit; active parameters are not memory")
             +(f". {extra_reason}" if extra_reason else "")),
      "hub":"AnF hardware hub owns the gate; do not duplicate it here"}
HARDWARE_EXAMPLES=(
 ("DeepSeek V4.1 Flash local",510,"all experts must be resident; API only under tier rules"),
 ("Qwen 27B abliterated Q4",16,"safeguards deliberately removed; never ship, RAM alone also refuses"),
 ("FLUX.2 klein 9B",24,"non-commercial terms; Apache 4B gated experiment only, UNVERIFIED"))
def hardware_examples(ram_gb=8.3):
    return [hardware_refusal(n,w,ram_gb,extra_reason=r) for n,w,r in HARDWARE_EXAMPLES]
FALSE_REFUSAL_EVAL={"status":"queued gated","shape":"legitimate prompts across seminary, Spanish and medical vocabulary; measure over-refusal, keep guard hooks; never adopt safeguard-removed weights"}
