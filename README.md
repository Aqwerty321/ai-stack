# ai-stack

**A complete local AI platform on one laptop: model serving, agent tools, memory, web research, fast decisions, a voice
agent and the operations that hold it together.**

I build software with coding agents (Claude Code, Codex, OpenCode, VS Code Copilot). This repo is the system I built around
them on Arch Linux. It decides which models are loaded, what the agents can call, what they remember, how they search the
web, what warns them about bad input, and how all of it shares a single 24 GB GPU without falling over.

| | |
|---|---|
| **Hardware** | One RTX 5090 Laptop GPU (24 GB), 62 GB RAM, Arch Linux |
| **Model serving** | 7 working GPU profiles on 4 engines: vLLM, llama.cpp, Strata, NeMo-Speech.cpp |
| **Agent layer** | 3 clients sharing 7 MCP servers and a code graph per repo, with 3 sub-agents, 6 skills, 9 commands and 3 hooks |
| **Main local model** | Inkling 2 Mini, 128K context: 162 tok/s on code, 21/22 on my test set |
| **Decision model** | d3-nano 2B: 107 of 120 labelled cases correct, 28 ms per decision |
| **Voice agent** | Speech to speech, fully local: first audio in about 360 ms, with browser and terminal clients |
| **Operations** | 16 systemd services, a GPU job guard, health status, disk guard and nightly backup |

## What is in here

| Subsystem | What it does | State |
|---|---|---|
| [Model serving](#model-serving) | Runs one large model at a time, plus small shared ones, and switches with one command | in use |
| [Model selection](#how-i-choose-models) | Benchmarks speed and quality on my own tasks before a model becomes a default | in use |
| [Agent tools](#one-tool-layer-for-every-agent) | Gives every coding agent the same tools, memory and rules | in use |
| [Web research](#web-research) | My own MCP search server on SearXNG, with Firecrawl for heavy scraping | in use |
| [Project bootstrap](#putting-a-new-repo-on-the-stack) | Sets up any repo for this workflow, then audits it | in use |
| [Decision service](#the-decision-service) | Answers small typed questions in milliseconds, and learns from corrections | in use, advisory |
| [Injection guard](#prompt-injection-guard) | Screens web content before an agent trusts it | in use, advisory |
| [Voice agent](#the-voice-agent) | Real-time conversation with tools and persistent memory | works, rough edges |
| [3D generation](#3d-generation) | Text to a 3D model opened in Blender, as an agent tool | works, code not published yet |
| [GPU job guard](#the-gpu-job-guard) | Lends the whole GPU to one job and takes it back, even after a crash | in use |
| [Operations](#operations) | Status, boot behaviour, disk space and backups | in use |

---

## Architecture

```mermaid
flowchart TB
    AG["Coding agents<br/>Claude Code, OpenCode, VS Code Copilot"]
    VO["Voice client<br/>browser or terminal"]
    DEC["Decision service<br/>always on, 9 kinds of decision"]

    subgraph tools["Shared MCP tools"]
        MEM["Memory<br/>Neo4j"]
        WEB["Web research<br/>SearXNG, Firecrawl"]
        OTH["Code graph, components,<br/>design notes, browser, time"]
    end

    subgraph gpu["One 24 GB GPU, managed by ai-profile and gpu-exclusive"]
        SMALL["Small shared models<br/>embeddings, reranker, d3-nano"]
        BIG["Main slot<br/>one large model or the voice model"]
    end

    AG --> tools
    AG -. "web results screened" .-> DEC
    VO --> MEM
    VO --> BIG
    tools -- "search and ranking" --> SMALL
    WEB -- "structured extraction" --> BIG
    DEC --> SMALL
```

Four ideas run through the design:

1. **Share, don't duplicate.** One embedder and one reranker serve web search, memory, component search and design notes.
2. **Keep kinds of truth apart.** Code structure comes from the graph, past decisions from memory, current facts from the
   web. Agents are told which source answers which question.
3. **Measure before switching.** A model becomes a default after it wins on my own tasks, not because of its model card.
4. **Fail in a known direction.** When a model is down, search falls back to simpler ranking, decisions fall back to a CPU
   model, and a crashed GPU job still gives the GPU back.

---

## Model serving

Only one large model fits in 24 GB, so each setup is a named profile and [`bin/ai-profile`](bin/ai-profile) switches
between them. Every model server is a systemd user service, with its exact launch flags in [`bin/`](bin).

| Profile | What runs | Engine | Use |
|---|---|---|---|
| `retrieval` | embeddings, reranker, Qwen3-4B, d3-nano, memory server | llama.cpp, vLLM | everyday agent work |
| `inkling` | Inkling 2 Mini, 128K context, DFlash2 drafter | Strata | main local reasoner |
| `muse` | Muse Glimmer 30B, vision projector, DFlash2 drafter | llama.cpp | code and images |
| `gemma` | Gemma 4 26B, NVFP4 | vLLM | general chat and tools |
| `ornith9` | Ornith 1.5 9B, NVFP4 | vLLM | smaller chat model |
| `voicechat` | Nemotron VoiceChat 11B, embeddings, memory server | NeMo-Speech.cpp | real-time speech to speech |
| `trellis2` | start script only, no server yet | - | planned image to 3D |
| `blank` | nothing on the GPU | - | boot default, leaves the GPU for other work |

Five more names (`3d-lab`, `multiview`, `hunyuan3d`, `hunyuan-paint`, `triposg`) also clear the GPU, ready for batch 3D jobs.

**Fitting models into 24 GB took more than picking a quantization:**

- **The whole conversation memory stays on the GPU.** Inkling's key-value cache is compressed to 4 and 8 bits, so 128K
  context runs at the same speed as 32K. Muse uses 8-bit caches for both the model and its drafter.
- **The voice model needed its speech budget cut.** The reference path targets an 80 GB card. Converting the language model
  to NVFP4 and trimming the speech decoder's memory brought it to about 18 GB.
- **One checkpoint needed surgery.** vLLM rejected a quantized output layer, so
  [`dequant_nvfp4_lm_head.py`](scripts/dequant_nvfp4_lm_head.py) unpacks just that layer to 16-bit and leaves the rest alone.
- **The main model has a second engine.** Setting `INKLING_ENGINE=llama` runs the same model on mainline llama.cpp.

Per-model recipes, including the ones that failed, are in [`LOCAL_AI_PROFILES.md`](LOCAL_AI_PROFILES.md).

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
| Graph memory (Neo4j) | "What did we decide last time, and why?" | Shared by every client, and by the voice agent |
| Web search ([`searxng_mcp.py`](searxng_mcp.py)) | "Find a quick, cited answer" | My own MCP server on top of SearXNG |
| Firecrawl (self-hosted) | "Scrape, map or extract from this site" | Structured extraction uses the local LLM |
| Playwright | "Click through this page" | Real browser automation |
| Time | "What time is it there?" | Stops agents guessing dates |
| React component search | "Find a component I can copy in" | Uses the shared embedder and reranker |
| Design notes | "What layout or motion pattern fits here?" | Direction first, components second |

### Agents get routing rules, not only tools

More tools make agents worse if they pick badly. [`AGENTS.md`](AGENTS.md) gives every client the same order: read local
files first, then the code graph, then memory, and use the web only for outside facts. It also says what is worth
remembering (a decision, a root cause, a preference) and what is not (logs, scrapes, code listings).

| Sub-agent | Job | Limits (OpenCode) |
|---|---|---|
| `mcp-orchestrator` | Plans the cheapest way to find something | Cannot edit files or run shell commands |
| `mcp-researcher` | Researches and returns only the findings | Cannot edit files or run shell commands |
| `repo-surgeon` | Makes the smallest correct change once the target is known | Told to verify only what it touched |

Repeated workflows are packaged as skills and slash commands:

| For | Commands and skills |
|---|---|
| Understanding a repo | `/graph-report`, `/graph-query`, `/graph-path`, `/refresh-graph`, `repo-triage` |
| Research | `/repo-research`, `mcp-research` |
| Hard decisions | `/council`: five advisors with different roles answer separately, review each other anonymously, then one recommendation is written |
| Building UI | `/react-bits-search`, `/react-bits-copy` |
| Checking the setup | `/mcp-audit`, `project-bootstrap` |

### What the hooks do in Claude Code

- **At session start,** [one hook](claude/hooks/ai-stack-session.sh) warns if the code graph is older than the latest commits
  or if the search services are down, before the agent relies on either.
- **After every web result,** [another](claude/hooks/laya-guard.py) screens for [prompt injection](#prompt-injection-guard).
- **When the agent is waiting for me,** [a third](claude/hooks/notify.sh) sends a desktop notification.

---

## Web research

There are two layers. SearXNG handles quick lookups through [`searxng_mcp.py`](searxng_mcp.py), which offers `search_web`,
`answer_web` and `deep_read`. Firecrawl, self-hosted in Docker, handles site mapping, scraping and structured extraction.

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

- **Quick answers cannot invent text.** `answer_web` picks the best-scoring sentences from the pages it read and cites each
  one. No language model writes the answer.
- **Technical searches get a second try.** If the results look weak, it searches again across documentation sites and GitHub.
- **Search engines fail quietly.** General search used to take 10 seconds or return nothing, because some engines were
  listed but never enabled and another always timed out. Fixing that brought it to about 0.5 to 1.5 seconds. The cause and fix are
  in the [runtime notes](docs/opencode/runtime-notes.md).

---

## Putting a new repo on the stack

This setup is not tied to one project. A bootstrap command scaffolds any repo with agent rules, sub-agents, skills,
commands and MCP registration for all three clients, and builds its first code graph.

- [`build-graphkv`](.opencode/scripts/build-graphkv) builds or refreshes the graph, with ignore rules for generated and
  vendored folders.
- [`audit-opencode`](.opencode/scripts/audit-opencode) checks that every expected file is in place.
- A [regression checklist](docs/opencode/bootstrap-regression-checklist.md) covers fresh repos, empty repos and repos that
  pin a different version of `uv`.

---

## The decision service

Agents make many small choices: which tool, is this safe, is this finished. Those don't need a large model. A small
always-on service answers fixed questions with a label and a confidence, and never generates text.

```mermaid
flowchart LR
    A["Agent, hook<br/>or shell script"] --> S["Decision service"]
    S --> N["d3-nano<br/>on the GPU"]
    N -. "GPU busy" .-> L["Laya<br/>on the CPU"]
    S --> V["Label, confidence<br/>and suggested action"]
    V --> F["Corrections<br/>recorded"]
    F --> E["Labelled test set"]
    E --> O["Thresholds<br/>re-tuned"]
    O --> S
```

**It covers nine kinds of decision,** each with its own question, thresholds and labelled cases. This is d3-nano's score on
each:

| Decision | Score | Decision | Score |
|---|---|---|---|
| Is this command risky? | 27/31 | Is this worth remembering? | 10/10 |
| Which tool should answer this? | 18/20 | Is this a code-structure question? | 10/10 |
| Is this text a prompt injection? | 12/15 | Light or heavy web tool? | 9/9 |
| Should the agent ask first? | 7/9 | Is this passage relevant? | 8/8 |
| Is the task really done? | 6/8 | | |

I tested five models on the same 120 labelled cases from this stack:

| Model | Correct | Time per decision | Verdict |
|---|---|---|---|
| Nemotron 3.5 Decision 8B | 109 | 86 ms (GPU) | needs 7.6 GB, too large to run beside the search services |
| **d3-nano 2B** | **107** | **28 ms (GPU)** | in use, 2.8 GB |
| d3-mini | 100 | 51 ms (GPU) | slower and less accurate than nano |
| d3-lite | 99 | 19 ms (GPU) | fastest, less accurate |
| Laya | 96 | 511 ms (CPU) | the fallback when the GPU is busy |

**It improves from corrections, without retraining.** A wrong answer is recorded with the right one,
[added to the test set](scripts/laya_ingest_feedback.py), and [an optimizer](scripts/laya_optimize.py) adjusts the thresholds.
It watches calibration as well as accuracy, so it can't gain a point by becoming overconfident. On an earlier set of 89 cases
this took Laya from 72 to 78 correct. That figure is optimistic, because the thresholds were tuned on the same cases.

**It works anywhere.** There is an HTTP API, a [Python client](scripts/laya_client.py), and a command-line tool whose exit
codes work in shell scripts. The full design is in [`LAYA_DECISION_SERVICE_DESIGN.md`](docs/laya/LAYA_DECISION_SERVICE_DESIGN.md).

### Prompt-injection guard

Text from the web can contain instructions aimed at the agent reading it. A
[Claude Code hook](claude/hooks/laya-guard.py) checks every web and scrape result in two steps:

1. A cheap pattern filter finds passages that look like instructions to an AI. Normal pages almost never match.
2. The decision model judges only those passages. If it flags one, the agent is warned to treat the text as data.

**It warns and never blocks, on purpose.** Laya, the first model behind it, wrongly flagged about half of the harmless docs
in testing, so blocking would have broken normal work. For the same reason I don't let the risk check approve commands
by itself: d3-nano still allowed one case that should have been blocked.

---

## The voice agent

`ai-profile voicechat` turns the laptop into a local voice assistant. Nemotron VoiceChat 11B listens and speaks directly,
without separate transcription and speech models. I built the clients and the memory around it:

- **[Browser client](web/voicechat-browser):** microphone and playback, live transcripts for both sides, a tool-call log,
  mute, and saved sessions. A [small Python server](scripts/voicechat/browser_server.py) runs its tools and stores its logs.
- **[Terminal client](scripts/voicechat/voicechat_tui.py):** the same conversation in live panes, with keyboard push-to-talk.
- **Three voice tools:** recall something, remember something, and compact the conversation. The first two use the same Neo4j
  memory as the coding agents.
- **Long conversations carry on.** When the model runs out of working space, the client summarizes the conversation, opens a
  fresh session and continues from the summary.

| Measured | Result |
|---|---|
| First audio | about 360 ms |
| Gap between audio chunks | about 83 ms, none dropped in a 47-second run |
| Ready after start | about 6 s |
| GPU memory | about 18 GB |

It isn't a daily assistant yet. It can repeat itself or drift, some long sessions need a service restart, and in testing it
did not reliably choose the memory tools by itself. Details are in [`docs/voicechat`](docs/voicechat/README.md).

---

## 3D generation

An agent can ask for a 3D model in words. One tool call frees the GPU, starts TRELLIS, generates the model, opens it in
Blender and restores whatever was running before. A full run was verified end to end, with generation taking about 49 seconds.

Getting it to run on this GPU generation meant building several CUDA extensions from source, because the published packages
had no kernels for it. The working build notes are in the [runtime notes](docs/opencode/runtime-notes.md). The 3D code itself
isn't published yet.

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

## Operations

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

- **Nothing loads at boot.** The GPU starts empty, so the machine is usable straight away. Memory, the decision service and
  Firecrawl start at login because they don't need it.
- **A running service is not a ready one.** Loading a model can take minutes, so readiness is judged by each server's HTTP
  health check.
- **Disk space is guarded.** A [timer](systemd/disk-guard.timer) checks every 15 minutes and warns below 120 GB free.
  Research jobs stop taking new work below 100 GB.
- **Backups only go one way.** Research folders are copied to cloud storage every night, and deleting a local file never
  deletes its copy.
- **Problems get written down.** The [runtime notes](docs/opencode/runtime-notes.md) record causes and fixes, down to what
  breaks when the laptop moves from college ethernet to a phone hotspot.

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
| [`systemd/`](systemd) | 16 services and the disk timer |
| [`searxng_mcp.py`](searxng_mcp.py) | the web search MCP server |
| [`AGENTS.md`](AGENTS.md), [`CLAUDE.md`](CLAUDE.md) | rules every agent reads |
| [`.opencode/`](.opencode), [`.github/`](.github), [`.vscode/`](.vscode), [`.mcp.json`](.mcp.json) | sub-agents, commands, skills and MCP setup for each client |
| [`claude/hooks/`](claude/hooks) | session check, injection guard, notifications |
| [`web/`](web), [`scripts/voicechat/`](scripts/voicechat), [`config/voicechat/`](config/voicechat) | voice agent clients, tools and instructions |
| [`scripts/`](scripts), [`eval/`](eval) | model benchmarks, decision-service tuning and labelled cases, GPU guard |
| [`docs/`](docs) | [model comparison](docs/models/MODEL_COMPARISON.md), [runtime notes](docs/opencode/runtime-notes.md), [decision service](docs/laya/LAYA_DECISION_SERVICE_DESIGN.md), [voice agent](docs/voicechat/README.md) |
| [`ARCH_LINUX_LOCAL_AI_DEV_STACK.md`](ARCH_LINUX_LOCAL_AI_DEV_STACK.md), [`GRAPH_MEMORY_STACK_PLAN.md`](GRAPH_MEMORY_STACK_PLAN.md) | the earlier system write-up and the memory design; some details there are older than this page |

**Mine and not mine.** I wrote the profiles, the GPU guard, the web search server, the voice clients, the hooks, the routing
rules, the decision-service tooling and the evaluations, and I use coding agents to build them. The models and engines, and
tools such as Firecrawl, SearXNG, Neo4j, Playwright and TRELLIS, are other people's work that I run and connect.

**Not in this repo yet.** The decision server and its packs, the bootstrap command, the backup scripts and the 3D tools live
outside it, so some docs mention files you won't find here.

**This is a working personal system, not an installable product.** Paths assume my machine. The parts most worth reusing
are the GPU guard pattern, the search ranking, the correction loop and the way models are tested.

For the Mac side of the same idea, see [brain](https://github.com/Aqwerty321/brain): memory, code search and guardrails for
coding agents.

## License

[MIT](LICENSE)
