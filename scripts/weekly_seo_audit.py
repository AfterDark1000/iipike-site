#!/usr/bin/env python3
"""Read-only public PageSpeed audit. Save compact measurements, not raw API payloads."""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import statistics
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

BASE = "https://iipike.ru/"
TARGETS = {"home": BASE, "article": BASE+"articles/ai-models-of-day-20261204-06/"}
CATEGORIES = ("performance", "accessibility", "best-practices", "seo")
METRICS = {"lcp_ms":"largest-contentful-paint","cls":"cumulative-layout-shift",
           "bytes":"total-byte-weight","tbt_ms":"total-blocking-time","fcp_ms":"first-contentful-paint"}

def extract(data):
    lh = data["lighthouseResult"]
    if lh.get("runtimeError"):
        raise ValueError("Lighthouse runtime error")
    result = {}
    for k in CATEGORIES:
        score = lh["categories"][k]["score"]
        if not isinstance(score,(int,float)) or not 0<=score<=1:
            raise ValueError("Missing category score")
        result[k] = round(score*100,1)
    for k,audit in METRICS.items():
        v = lh["audits"][audit]["numericValue"]
        if not isinstance(v,(int,float)) or not 0<=v<float("inf"):
            raise ValueError("Invalid metric")
        result[k] = v
    issues = {}
    for k in ("color-contrast","heading-order","image-alt","link-name","button-name"):
        a = lh["audits"].get(k,{})
        if a.get("score") == 0:
            issues[k] = [{"selector":str(i.get("node",{}).get("selector",""))[:400],
                          "explanation":str(i.get("node",{}).get("explanation",""))[:500]}
                         for i in a.get("details",{}).get("items",[])[:10]]
    return {"metrics":result,"issues":issues,"lighthouse_version":lh.get("lighthouseVersion")}

def measure(url,strategy,key):
    params=[("url",url),("strategy",strategy)]+[("category",c) for c in CATEGORIES]
    if key:
        params.append(("key",key))
    try:
        with urlopen("https://www.googleapis.com/pagespeedonline/v5/runPagespeed?"+urlencode(params),timeout=120) as response:
            return extract(json.load(response))
    except HTTPError as e:
        return {"error":"HTTP "+str(e.code)}
    except (URLError,TimeoutError,OSError):
        return {"error":"Network/timeout"}
    except (ValueError,KeyError,TypeError):
        return {"error":"Invalid or incomplete Lighthouse response"}

def summarize(samples):
    valid=[s for s in samples if "metrics" in s]
    median={k:statistics.median(s["metrics"][k] for s in valid) for k in (*CATEGORIES,*METRICS)} if len(valid)>=2 else None
    return {"valid":len(valid),"attempted":len(samples),"median":median,"samples":samples}

def report(current, previous=None):
    lines=["# HPII — weekly public PageSpeed audit",current["at"],"",
           "| Page | Device | Valid samples | Perf. | LCP (s) | KiB | CLS | SEO | A11y |",
           "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    previous=previous or {}
    for item in current["results"]:
        m=item["median"]
        label=item["page"]; device=item["device"]
        if m is None:
            lines.append(f"| {label} | {device} | {item['valid']}/{item['attempted']} | — | — | — | — | — | — |")
        else:
            lines.append(f"| {label} | {device} | {item['valid']}/{item['attempted']} | {m['performance']:g} | {m['lcp_ms']/1000:.2f} | {m['bytes']/1024:.0f} | {m['cls']:.3f} | {m['seo']:g} | {m['accessibility']:g} |")
    lines+=["","At least 2 successful samples needed for a median. Missing values are not zero. Lab scores are not field data.",""]
    for item in current["results"]:
        name=item["page"]+"/"+item["device"]; m=item["median"]
        errors=[s["error"] for s in item["samples"] if "error" in s]
        if errors:
            lines.append(f"- {name}: errors: "+", ".join(errors))
        if m:
            old=next((i.get("median") for i in previous.get("results",[]) if i["page"]==item["page"] and i["device"]==item["device"] and i["url"]==item["url"]),None)
            if old:
                lines.append(f"- {name}: vs {previous.get('at','previous report')}: performance {m['performance']-old['performance']:+g}, LCP {(m['lcp_ms']-old['lcp_ms'])/1000:+.2f} s, transfer {(m['bytes']-old['bytes'])/1024:+.0f} KiB.")
            if m["seo"]<100 or m["accessibility"]<96 or m["performance"]<90 or m["lcp_ms"]>2500 or m["cls"]>.1 or (item["page"]=="home" and m["bytes"]>1048576):
                lines.append(f"- REVIEW {name}: threshold exceeded (diagnostic only, no publication blocking).")
        seen=set()
        for s in item["samples"]:
            for audit, entries in s.get("issues",{}).items():
                for entry in entries:
                    pair=(audit,entry["selector"])
                    if pair not in seen:
                        seen.add(pair)
                        lines.append(f"- {name}: {audit}: {entry['selector']} — {entry['explanation']}".replace("\n"," "))
    return "\n".join(lines)+"\n"

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--previous",type=Path)
    p.add_argument("--samples",type=int,choices=(1,3),default=3)
    args=p.parse_args()
    previous=None
    if args.previous and args.previous.is_file():
        try:
            previous=json.loads(args.previous.read_text())
        except (ValueError,OSError):
            pass
    results=[]
    blocked=False
    key=os.environ.get("PSI_API_KEY","")
    for name,url in TARGETS.items():
        for device in ("mobile","desktop"):
            samples=[]
            for _ in range(args.samples):
                s={"error":"Skipped after API quota/auth rejection"} if blocked else measure(url,device,key)
                samples.append(s)
                if s.get("error") in ("HTTP 429","HTTP 403","HTTP 401"):
                    blocked=True
                if not blocked:
                    time.sleep(2)
            results.append({"page":name,"url":url,"device":device,**summarize(samples)})
    data={"schema_version":1,"at":dt.datetime.now(dt.timezone.utc).isoformat(),"results":results}
    args.out.mkdir(parents=True,exist_ok=True)
    (args.out/"measurements.json").write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n")
    summary=report(data,previous)
    (args.out/"summary.md").write_text(summary)
    print(summary)
    # Results remain available even if Google rejects a request. Never block publication.
    return 0 if all(i["median"] is not None for i in results) else 2

if __name__=="__main__":
    raise SystemExit(main())
