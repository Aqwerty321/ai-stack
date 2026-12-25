#!/usr/bin/env python3
"""Compare local LLMs behind an OpenAI-compatible URL: speed (one request) and a 22-item auto-graded set.

Results and limits: docs/models/MODEL_COMPARISON.md. The code items need bwrap.

Quality = 10 reasoning (brute-forced keys), 6 code (fuzzed against references, sandboxed), 6 JSON extraction.
Rows are appended to OUT as they finish, so a crash or timeout keeps what was done.
"""
import argparse, json, random, re, subprocess, tempfile, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from itertools import permutations, product, combinations

ap = argparse.ArgumentParser()
ap.add_argument("name"); ap.add_argument("url"); ap.add_argument("model")
ap.add_argument("--extra", default="{}", help="JSON merged into every request")
ap.add_argument("--max", type=int, default=4096); ap.add_argument("--conc", type=int, default=1)
ap.add_argument("--items", default="", help="comma list of quality item numbers 0-21"); ap.add_argument("--only", default="speed,reason,code,extract"); ap.add_argument("--out", required=True)
a = ap.parse_args()


def paths():
    @lru_cache(None)
    def f(x, y):
        return 0 if (x, y) == (3, 3) or x < 0 or y < 0 else 1 if (x, y) == (0, 0) else f(x-1, y) + f(x, y-1)
    return f(6, 6)


def tile():
    @lru_cache(None)
    def f(cells):
        if not cells: return 1
        c = min(cells); r = cells - {c}
        return sum(f(r - {n}) for n in ((c[0]+1, c[1]), (c[0], c[1]+1)) if n in r)
    return f(frozenset(product(range(8), range(3))))


REASON = [
    ("How many permutations of 1..6 have no fixed point and send 1 to 2?", sum(p[0] == 2 and all(p[i] != i+1 for i in range(6)) for p in permutations(range(1, 7)))),
    ("How many shortest lattice paths go from (0,0) to (6,6) without passing through (3,3)?", paths()),
    ("What is 3^2026 mod 100?", pow(3, 2026, 100)),
    ("In how many ways can 20 be written as a sum of three distinct positive integers, order ignored?", sum(x+y+z == 20 for x, y, z in combinations(range(1, 20), 3))),
    ("What is the smallest integer n > 1 with n^2 leaving remainder 1 when divided by 840?", next(n for n in range(2, 999) if n*n % 840 == 1)),
    ("How many binary strings of length 10 contain no three consecutive 1s?", sum("111" not in "".join(s) for s in product("01", repeat=10))),
    ("How many integers from 1 to 1000 are divisible by exactly one of 3, 5 and 7?", sum((n % 3 == 0)+(n % 5 == 0)+(n % 7 == 0) == 1 for n in range(1, 1001))),
    ("In how many ways can a 3x8 board be tiled with 1x2 dominoes?", tile()),
    ("How many distinct necklaces of 6 beads in 3 colours exist, counting rotations as the same but reflections as different?", len({min(s[i:]+s[:i] for i in range(6)) for s in product("abc", repeat=6)})),
    ("A, B, C, D, E sit in a row. A is not at an end, B is immediately left of C, and D is not adjacent to E. How many arrangements are there?",
     sum(p.index("A") not in (0, 4) and p.index("C") - p.index("B") == 1 and abs(p.index("D") - p.index("E")) != 1 for p in permutations("ABCDE"))),
]
F = "import random\nrandom.seed(7)\n"
CODE = [
    ("def match(p, s): full-string regex match for patterns with literals, '.', and the postfix operators '*', '+', '?' on single characters; do not import re",
     F + "import re\nfor _ in range(3000):\n p=''.join(random.choice('ab.')+random.choice(['','','*','+','?']) for _ in range(random.randint(0,5)))\n s=''.join(random.choice('abc') for _ in range(random.randint(0,6)))\n assert bool(match(p,s))==bool(re.fullmatch(p,s)),(p,s)"),
    ("def parse(s): parse a JSON document (objects, arrays, strings with all escapes including \\uXXXX, numbers, true, false, null, whitespace) into Python values; do not import json; raise ValueError on invalid input",
     F + "import json\ndef g(d):\n r=random.random()\n if d==0 or r<.5: return random.choice([1,-2.5,3e5,'a\"b\\\\\\n\\u00e9',True,False,None,'',0])\n return [g(d-1) for _ in range(3)] if r<.75 else {str(i)+'k\\t':g(d-1) for i in range(3)}\nfor _ in range(500):\n v=g(3); assert parse(json.dumps(v,indent=random.choice([None,2])))==v\nfor b in ['[1,]','{\"a\"}','tru','[1 2]','\"a','01','']:\n try: parse(b)\n except ValueError: continue\n raise AssertionError(b)"),
    ("def best(jobs): jobs is a list of (start, end, profit); return the maximum total profit of non-overlapping jobs (a job may start when another ends)",
     F + "def bf(j):\n b=0\n for m in range(1<<len(j)):\n  c=sorted(j[i] for i in range(len(j)) if m>>i&1)\n  if all(x[1]<=y[0] for x,y in zip(c,c[1:])): b=max(b,sum(x[2] for x in c))\n return b\nfor _ in range(300):\n j=[(s,s+random.randint(1,6),random.randint(1,9)) for s in (random.randint(0,12) for _ in range(random.randint(0,8)))]\n assert best(list(j))==bf(j)"),
    ("class LFU: __init__(self, capacity), get(self, key) returning -1 if missing, put(self, key, value); evict the least frequently used key, ties broken by least recently used; get and put on an existing key both count as uses",
     F + "class R:\n def __init__(s,c): s.c=c;s.d={};s.t=0\n def get(s,k):\n  s.t+=1\n  if k not in s.d: return -1\n  e=s.d[k];e[1]+=1;e[2]=s.t;return e[0]\n def put(s,k,v):\n  s.t+=1\n  if s.c<=0: return\n  if k in s.d: e=s.d[k];e[0]=v;e[1]+=1;e[2]=s.t;return\n  if len(s.d)>=s.c: del s.d[min(s.d,key=lambda q:(s.d[q][1],s.d[q][2]))]\n  s.d[k]=[v,1,s.t]\nfor c in (1,2,3):\n x,y=LFU(c),R(c)\n for _ in range(2000):\n  k=random.randint(0,5)\n  if random.random()<.5: assert x.get(k)==y.get(k)\n  else: v=random.random(); x.put(k,v); y.put(k,v)"),
    ("def solve(board): board is a 9x9 list of lists with 0 for empty; return the solved sudoku as a new 9x9 list of lists",
     "b=[[int(c) for c in r] for r in ['800000000','003600000','070090200','050007000','000045700','000100030','001000068','008500010','090000400']]\nr=solve([x[:] for x in b])\nS=set(range(1,10))\nassert all(set(x)==S for x in r) and all({r[i][j] for i in range(9)}==S for j in range(9))\nassert all({r[i+a][j+c] for a in range(3) for c in range(3)}==S for i in (0,3,6) for j in (0,3,6))\nassert all(b[i][j] in (0,r[i][j]) for i in range(9) for j in range(9))"),
    ("def calc(s): evaluate an integer arithmetic string with + - * ( ) unary minus and spaces, with normal precedence, without eval; return an int",
     F + "def g(d):\n if d==0: return str(random.randint(0,20))\n o=random.choice(['+','-','*','(','u'])\n return '('+g(d-1)+')' if o=='(' else '-('+g(d-1)+')' if o=='u' else g(d-1)+' '+o+random.choice(['',' '])+g(d-1)\nfor _ in range(500):\n e=g(random.randint(0,4)); assert calc(e)==eval(e),e"),
]
rnd = random.Random(3)


def doc(i):
    names = rnd.sample(["Orbit Lamp", "Fjord Chair", "Pico Router", "Quill Desk", "Nova Kettle", "Argo Pack"], 4)
    items, lines = [], []
    for n in names:
        was, now, stock = rnd.randint(60, 400), rnd.randint(20, 59), rnd.choice([0, rnd.randint(1, 40)])
        sku = f"{n[0]}{rnd.randint(100, 999)}-{rnd.choice('XYZ')}"
        items.append({"name": n, "sku": sku, "price": now, "in_stock": stock > 0})
        lines.append(rnd.choice([f"### {n}\nWas ~~${was}~~ now **${now}** | ref {sku} | " + (f"{stock} left" if stock else "Sold out"),
                                 f"* {n} ({sku}), list price USD {was}, our price USD {now}. " + ("Ships today." if stock else "Back in stock soon, join the waitlist.")]))
    lines.insert(rnd.randint(1, 3), "\n> Sponsored: Zed Blender (Z999-Q) only $19 at our partner store!\n")
    return "Home / Deals / Page %d\nAccept cookies? [Yes] [No]\n\n" % i + "\n".join(lines) + "\n\nShipping $5. (c) 2026", items


EXTRACT = [doc(i) for i in range(6)]
SPEED = {"prose": "Write a detailed 500-word essay on how tides shaped early human settlements.",
         "code": "Write a complete Python module implementing an LRU cache with TTL, type hints, docstrings and unit tests.",
         "json": "Output only a JSON array of 25 fictional employees with id, name, email, department, salary and start_date."}


def post(body):
    return urllib.request.urlopen(urllib.request.Request(
        a.url + "/v1/chat/completions", json.dumps({"model": a.model, "temperature": 0, **json.loads(a.extra), **body}).encode(),
        {"content-type": "application/json", "authorization": "Bearer dummy"}), timeout=600)


def chat(prompt):
    d = json.loads(post({"messages": [{"role": "user", "content": prompt}], "max_tokens": a.max}).read())
    return d["choices"][0]["message"].get("content") or "", d["usage"]["completion_tokens"], d["choices"][0]["finish_reason"]


def stream(prompt, n):
    t0 = time.perf_counter(); first = last = None; u = {}
    for line in post({"messages": [{"role": "user", "content": prompt}], "max_tokens": n, "stream": True, "stream_options": {"include_usage": True}}):
        if line.startswith(b"data: ") and b"[DONE]" not in line:
            d = json.loads(line[6:]); u = d.get("usage") or u
            if any((c.get("delta") or {}).get(k) for c in d.get("choices", []) for k in ("content", "reasoning_content", "reasoning")):
                last = time.perf_counter(); first = first or last
    return u, first - t0, (u["completion_tokens"] - 1) / max(last - first, 1e-6)


def save(row):
    with open(a.out, "a") as fh: fh.write(json.dumps([a.name, *row]) + "\n")


def run(job):
    kind, i = job; t0 = time.time()
    if kind == "reason":
        q, want = REASON[i]; t, n, f = chat(q + "\nEnd with a line 'ANSWER: <integer>'.")
        m = re.findall(r"ANSWER:\D*?(-?\d[\d,]*)", t); ok = bool(m) and int(m[-1].replace(",", "")) == want; why = (want, m[-1:], f)
    elif kind == "code":
        spec, test = CODE[i]; t, n, f = chat("Write this in Python 3 (standard library only). Reply with one python code block only.\n" + spec)
        m = re.findall(r"```(?:python)?\n(.*?)```", t, re.S)
        with tempfile.TemporaryDirectory() as d:
            open(d + "/t.py", "w").write((m[-1] if m else "raise SystemExit('no code')") + "\n" + test + "\n")
            p = subprocess.run(["bwrap", "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
                                "--ro-bind", d, "/w", "--unshare-all", "--die-with-parent", "prlimit", "--as=1500000000",
                                "timeout", "20", "python3", "-I", "/w/t.py"], capture_output=True, text=True)
        ok = p.returncode == 0; why = (spec[:22], f, p.stderr.strip()[-90:])
    else:
        text, want = EXTRACT[i]
        t, n, f = chat("Extract every product this shop sells from the page (skip sponsored items). Reply with only a JSON array of objects with keys "
                       "name (string, without the sku), sku (string), price (current price, number) and in_stock (boolean). Use exactly these four keys. "
                       "Keep the products in the order they appear.\n\n" + text)
        try:
            got = json.loads(re.search(r"\[.*\]", t, re.S).group(0)); ok = got == want
        except Exception as e: got = repr(e)[:60]; ok = False
        why = (f, "page", i, [g for g in got if g not in want][:2] if isinstance(got, list) else got)
    row = (kind, ok, n, why, round(time.time() - t0, 1)); save(row); return row


if "speed" in a.only:
    stream("Say hi.", 16)
    for k, p in SPEED.items():
        u, ttft, tps = stream(p, 500); save(("speed", k, tps, ttft)); print(f"{a.name} {k:5} {tps:6.1f} tok/s  first token {ttft*1000:.0f} ms", flush=True)
    u, ttft, _ = stream("Log line: service rag-embed restarted, code 0, latency nominal.\n" * 300 + "\nIn one word, which service restarted?", 48)
    save(("speed", "prefill", u["prompt_tokens"] / ttft, ttft)); print(f"{a.name} prefill {u['prompt_tokens']/ttft:.0f} tok/s", flush=True)
jobs = [(k, i) for k, s in (("reason", REASON), ("code", CODE), ("extract", EXTRACT)) if k in a.only for i in range(len(s))]
if a.items: jobs = [jobs[int(i)] for i in a.items.split(",")]
if jobs:
    t = time.time()
    with ThreadPoolExecutor(a.conc) as ex: rs = list(ex.map(run, jobs))
    tot = {k: f"{sum(r[1] for r in rs if r[0] == k)}/{sum(r[0] == k for r in rs)}" for k in dict.fromkeys(j[0] for j in jobs)}
    print(f"{a.name} {tot} total {sum(r[1] for r in rs)}/{len(rs)} tokens={sum(r[2] for r in rs)} secs={time.time()-t:.0f}")
    for r in rs:
        if not r[1]: print("   miss", r[0], r[3])
