# ai-stack

**A self-hosted AI engineering platform on one laptop.** It serves local LLMs, gives three coding agents the same tools
and memory, tests models before they become defaults, and shares a single 24 GB GPU safely between all of it.

I use coding agents (Claude Code, Codex, OpenCode, VS Code Copilot) to build software, and this repo is the system I
built around them: what they can call, what they remember, which local models back them, and what stops them from breaking
things.

| | |
|---|---|
| **Hardware** | One RTX 5090 Laptop GPU (24 GB), 62 GB RAM, Arch Linux |
| **Local models** | 4 large LLMs and a voice model, one loaded at a time, on 4 engines (vLLM, llama.cpp, Strata, NeMo-Speech.cpp); plus a small LLM, embeddings, reranking and a decision model |
| **Agent clients** | Claude Code, OpenCode and VS Code Copilot share the same 7 MCP servers, plus a code graph per repo |
| **Main local model** | Inkling 2 Mini, 128K context: 162 tok/s on code, 21/22 on my test set |
| **Decision model** | d3-nano 2B: 107 of 120 labelled cases correct, 28 ms per decision |
| **GPU job guard** | Stops the model services, runs a job with about 22 GB free, and restores them even if the caller crashes |

**Contents:** [Architecture](#architecture) · [Choosing models](#how-i-choose-models) ·
[Tools for agents](#one-tool-layer-for-every-agent) · [Decisions and guardrails](#small-decisions-and-guardrails) ·
[GPU profiles](#gpu-profiles) · [GPU job guard](#the-gpu-job-guard) · [What failed](#what-did-not-work) ·
[Repo map](#repo-map)

---

## Architecture

```mermaid
flowchart TB
    subgraph clients["Coding agents"]
        CC["Claude Code"]
        OC["OpenCode"]
        VS["VS Code Copilot"]
    end

    subgraph tools["Shared MCP tools"]
        CG["Code graph<br/>GraphKV"]
        MEM["Graph memory<br/>Neo4j"]
        WEB["Web search and scraping<br/>SearXNG, Firecrawl"]
        BR["Browser, time,<br/>UI components, design notes"]
    end

    subgraph models["Local model services on one 24 GB GPU"]
        EMB["Embeddings<br/>Qwen3 0.6B"]
        RER["Reranker<br/>Qwen3 0.6B"]
        LLM["LLM slot<br/>one model at a time"]
        DEC["Decision model<br/>d3-nano 2B"]
    end

    PROF["ai-profile<br/>switches what is loaded"]
    GUARD["gpu-exclusive<br/>borrows the GPU for a job"]

    clients --> tools
    CC -. "web results screened" .-> DEC
    MEM --> EMB
    WEB --> EMB
    WEB --> RER
    WEB -- "structured extraction" --> LLM
    PROF --> models
    GUARD --> models
```

Three ideas run through the design:

1. **Share, don't duplicate.** One embedder and one reranker serve web search, memory and UI component search.
2. **Keep kinds of truth apart.** Code structure comes from the graph, past decisions from memory, current facts from the
   web. Agents are told which source answers which question.
3. **Measure before switching.** A model becomes a default after it wins on my own tasks, not because of its model card.

---

## How I choose models

Latest round: December 2026, one request at a time, temperature 0. Quality is 22 automatically graded items: 10 reasoning
questions with brute-forced answers, 6 coding tasks fuzzed against a reference in a sandbox, and 6 JSON extractions from
messy shop pages.

| Model | Prose / code / JSON (tok/s) | Reasoning | Code | Extraction | Total | Role |
|---|---|---|---|---|---|---|
| **Inkling 2 Mini, 128K context** | 116 / 162 / 160 | 10/10 | 5/6 | 6/6 | **21/22** | main reasoner |
| Muse Glimmer 30B | 51 / 133 / 206 | 8/10 | 6/6 | 6/6 | 20/22 | alternative, accepts images |
| Gemma 4 26B | 97 / 100 / 100 | 8/10 | 4/6 | 6/6 | 18/22 | alternative |
| Qwen3-4B | 144 / 147 / 147 | 8/10 | 1/6 | 3/6 | 12/22 | light helper only |

**What each model is good and bad at here**

- **Inkling 2 Mini:** the best balance of speed and quality. It always reasons before answering, so I cap its output and
  run it at low reasoning effort. On llama.cpp, low effort also scored higher than the default (19 against 16).
- **Muse 30B:** the only one with a perfect coding score in this table, and the fastest at JSON. It is slow at prose,
  because its speculative drafter guesses structured text far better than free text.
- **Gemma 4 26B:** steady speed on every kind of output, but weaker at code than the two above.
- **Qwen3-4B:** as fast as models many times its size and equal to two of them at reasoning, yet it fails most coding
  tasks. A speed chart alone would have made it look like a good default.

**Lessons that changed my setup**

- **More speculative draft tokens is not better.** Inkling on llama.cpp ran faster with 3 draft tokens (120 / 137 / 146
  tok/s) than with the drafter's own 7 (99 / 129 / 133). With no drafter it ran at 94.
- **A bigger context window is not free.** Inkling can load a 1M window by moving memory to system RAM, but a
  111K-token prompt then wrote at 25 tok/s. At 128K everything stays on the GPU: a 115K prompt writes at 51 tok/s, and
  a follow-up question starts in 0.2 s. I run it at 128K.
- **The serving setup is part of the model.** At 32K context, the same model scored 22 on one engine and quantization, and 19
  on another.

22 items is a small set, so a gap of one or two is noise. One coding task was also slightly stricter for Muse, Gemma and
Qwen. Every table, the method and the limits are in
[`docs/models/MODEL_COMPARISON.md`](docs/models/MODEL_COMPARISON.md); the script is
[`scripts/bench_model_quality.py`](scripts/bench_model_quality.py).

---

## One tool layer for every agent

Switching agents should not mean losing tools or context. Claude Code, OpenCode and VS Code Copilot all register the same
local MCP servers, so a decision saved from one is available in the others.

| Server | Answers | Notes |
|---|---|---|
| Code graph ([GraphKV-Engine](https://github.com/Aqwerty321/GraphKV-Engine)) | "What calls this? How do these parts connect?" | My own project; registered per repo |
| Graph memory (Neo4j) | "What did we decide last time, and why?" | Shared by every client |
| Web search ([`searxng_mcp.py`](searxng_mcp.py)) | "Find a quick, cited answer" | My MCP server on top of SearXNG |
| Firecrawl (self-hosted) | "Scrape, map or extract from this site" | Structured extraction uses the local LLM |
| Playwright | "Click through this page" | Real browser automation |
| Time | "What time is it there?" | Stops agents guessing dates |
| React component search, design notes | "Find a component or a layout pattern" | Uses the shared embedder and reranker |

### Agents get routing rules, not only tools

More tools make agents worse if they pick badly. [`AGENTS.md`](AGENTS.md) gives every client the same order: read local
files first, then the code graph, then memory, and use the web only for outside facts.

There are also three narrow sub-agents, defined for OpenCode and VS Code Copilot in this repo:

| Sub-agent | Job | Limits (OpenCode) |
|---|---|---|
| `mcp-orchestrator` | Plans the cheapest way to find something | Cannot edit files or run shell commands |
| `mcp-researcher` | Researches and returns only the findings | Cannot edit files or run shell commands |
| `repo-surgeon` | Makes the smallest correct change once the target is known | Told to verify only what it touched |

### How web search works

`searxng_mcp.py` is more than a wrapper. Raw search results are noisy, and every bad result costs an agent tokens.

```mermaid
flowchart LR
    Q["Query"] --> S["SearXNG"]
    S -- "nothing found" --> F["Firecrawl search"]
    S --> P["Fetch top pages<br/>in parallel"]
    F --> P
    P --> E["Embedding similarity<br/>+ source quality score"]
    E --> R["Reranker"]
    R --> A["Cited answer<br/>or ranked list"]
```

The source score favours official docs and reference sites, and marks down gated pages, social media and raw dumps. If the
embedder or reranker is down, search still works with simpler ranking.

---

## Small decisions and guardrails

Agents make many small choices: which tool, is this safe, is this finished. Those don't need a large model. A decision
service answers fixed questions with a label and a confidence, and never generates text.

I tested five models on 120 labelled cases from this stack:

| Model | Correct | Time per decision | Verdict |
|---|---|---|---|
| Nemotron 3.5 Decision 8B | 109 | 86 ms (GPU) | needs 7.6 GB, too large to run beside the search services |
| **d3-nano 2B** | **107** | **28 ms (GPU)** | in use, 2.8 GB |
| d3-mini | 100 | 51 ms (GPU) | slower and less accurate than nano |
| d3-lite | 99 | 19 ms (GPU) | fastest, less accurate |
| Laya | 96 | 511 ms (CPU) | the fallback when the GPU is busy |

d3-nano's score by type of decision:

| Decision | Score | Decision | Score |
|---|---|---|---|
| Is this command risky? | 27/31 | Is this worth remembering? | 10/10 |
| Which tool should answer this? | 18/20 | Is this a code-structure question? | 10/10 |
| Is this text a prompt injection? | 12/15 | Light or heavy web tool? | 9/9 |
| Should the agent ask first? | 7/9 | Is this passage relevant? | 8/8 |
| Is the task really done? | 6/8 | | |

### Prompt-injection guard

Text from the web can contain instructions aimed at the agent reading it. A
[Claude Code hook](claude/hooks/laya-guard.py) checks every web and scrape result in two steps:

1. A cheap pattern filter finds passages that look like instructions to an AI. Normal pages almost never match.
2. The decision model judges only those passages. If it flags one, the agent is warned to treat the text as data.

**It warns and never blocks, on purpose.** Laya, the first model behind it, wrongly flagged about half of the harmless docs
in testing, so blocking would have broken normal work. For the same reason I don't let the risk check approve commands
by itself: d3-nano still allowed one case that should have been blocked. Wrong verdicts can be recorded and added to
the test set.

---

## GPU profiles

Only one large model fits in 24 GB, so each setup is a named profile and [`bin/ai-profile`](bin/ai-profile) switches
between them. Every model server is a systemd user service, and each has its start command in [`bin/`](bin).

| Profile | What runs | Use |
|---|---|---|
| `retrieval` | embeddings, reranker, Qwen3-4B, d3-nano, memory server | everyday agent work |
| `inkling` | Inkling 2 Mini on Strata, 128K context | main local reasoner |
| `muse` | Muse Glimmer 30B on llama.cpp with a drafter | code and images |
| `gemma` | Gemma 4 26B on vLLM (NVFP4) | general chat and tools |
| `ornith9` | Ornith 1.5 9B on vLLM (NVFP4) | smaller chat model |
| `voicechat` | Nemotron VoiceChat 11B, embeddings, memory server | realtime speech to speech, first audio in about 360 ms |
| `trellis2` | TRELLIS.2 | image to 3D |
| `blank` | nothing on the GPU | boot default, leaves the GPU for other work |

One command shows what is really running, including HTTP health, because "active" in systemd does not mean a model has
finished loading:

```text
$ ai-profile status          (trimmed)
Profile now:   blank + d3-nano decisions
Boot default:  blank (GPU free)
gpu-exclusive: idle

Service                     boot      state     health
rag-embed                   disabled  inactive  -
rag-rerank                  disabled  inactive  -
local-reasoner              disabled  inactive  -
decide-gpu                  disabled  active    ok
neo4j-memory-mcp            enabled   active    up (http 404)
inkling                     disabled  inactive  -
laya-decide                 enabled   active    ok

GPU
  NVIDIA GeForce RTX 5090 Laptop GPU: 3991 / 24463 MiB used, 2% util, 49.66 C, 22.57 W
```

---

## The GPU job guard

Batch jobs need the whole GPU, but the agents depend on the services already using it. Stopping them by hand means that
one crashed job leaves every agent without search and memory. [`bin/gpu-exclusive`](bin/gpu-exclusive) handles it:

```bash
gpu-exclusive -n eval -t 7200 -m 32 -- python run_eval.py    # name, time limit (s), RAM limit (GiB)
```

```mermaid
flowchart LR
    A["Take the<br/>GPU lock"] --> B["Record which<br/>services run"]
    B --> C["Stop them"]
    C --> D["Run the job,<br/>checked twice a second"]
    D --> E["Restart the same services,<br/>one at a time"]
    E --> F["Wait for each<br/>HTTP health check"]
    D -. "crash, timeout or<br/>caller dies" .-> E
```

- **Recovery does not depend on the caller.** The job runs in its own systemd unit, and restoring is that unit's
  `ExecStopPost` step. It still happens if the agent, terminal or supervisor is killed.
- **Nothing stops until the plan is saved.** The list of running services is written to disk before the first one is
  stopped. A failed restore blocks the next job instead of hiding the problem.
- **Limits protect the machine.** A job is stopped if free GPU memory drops below 3 GB, the GPU reaches 90 °C, free RAM
  drops below 8 GB, or time runs out.
- **It only touches services on its own list,** and restores exactly what was running before.

A full cycle adds about 80 seconds. Code: [`gpu_runtime.py`](scripts/surface_lifting/gpu_runtime.py).

---

## What did not work

- **Gemma 4 31B on this GPU.** Its model card says it fits an RTX 5090. That holds for the 32 GB desktop card, not for
  the 24 GB laptop version.
- **Nemotron 30B with speculative decoding.** Both official variants ran out of memory while loading the drafter, and a
  reduced setup without one failed too.
- **Tuning my way past a weak classifier.** Adjusting Laya's thresholds did not fix its command-risk errors, because the
  limit was the model. Changing the model did help.
- **Enabling voice and search services together at boot.** They conflict over the GPU, so the machine quietly started in the wrong one.
  Now nothing uses the GPU at login, and `status` shows both the current and the boot profile.
- **Newer Firecrawl MCP releases.** They send fields that only the hosted service accepts, so the version is pinned.
- **A GPU driver update broke the job guard.** Temperature changed from `54` to `54.16`, and the parser expected a whole
  number. The next failure was a safety margin too large for the last service to restart. Both are fixed.

---

## Repo map

| Path | Contents |
|---|---|
| [`bin/`](bin) | `ai-profile`, `gpu-exclusive`, `disk-guard`, and a start script for each service |
| [`systemd/`](systemd) | service and timer units |
| [`AGENTS.md`](AGENTS.md), [`CLAUDE.md`](CLAUDE.md) | instructions every agent reads |
| [`.opencode/`](.opencode), [`.github/`](.github), [`.vscode/`](.vscode), [`.mcp.json`](.mcp.json) | sub-agents, commands, skills and MCP setup per client |
| [`claude/hooks/`](claude/hooks) | injection guard, session health check, desktop notifications |
| [`scripts/`](scripts), [`eval/`](eval) | model benchmarks, decision-model evaluation and labelled cases, GPU guard, voice clients |
| [`docs/`](docs) | [model comparison](docs/models/MODEL_COMPARISON.md), [runtime notes](docs/opencode/runtime-notes.md), [decision service design](docs/laya/LAYA_DECISION_SERVICE_DESIGN.md), [voice setup](docs/voicechat/README.md) |

**Mine and not mine.** I wrote the profiles, the GPU guard, the web search server, the hooks, the routing rules and the
evaluations, and I use coding agents to build them. The models and engines, and tools such as Firecrawl, SearXNG, Neo4j
and Playwright, are other people's work that I run and connect.

**This is a working personal system, not an installable product.** Paths assume my machine. The parts most worth reusing
are the GPU guard pattern, the search ranking and the way models are tested.

## License

[MIT](LICENSE)
