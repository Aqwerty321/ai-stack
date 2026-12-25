# Choosing local models

How the models in this stack were chosen, with the measurements behind each choice. Measured on 2026-12-24 on one
RTX 5090 Laptop GPU (24 GB), one request at a time, temperature 0.

## Main models

| Model | Engine | Prose / code / JSON (tok/s) | Reasoning | Code | Extraction | Total |
|---|---|---|---|---|---|---|
| Inkling 2 Mini, 32K context | Strata SQ-20 + DFlash2 | 114 / 146 / 173 | 10/10 | 6/6 | 6/6 | **22/22** |
| Inkling 2 Mini, 128K context (in use) | Strata SQ-20 + DFlash2 | 116 / 162 / 160 | 10/10 | 5/6 | 6/6 | 21/22 |
| Muse Glimmer 30B | llama.cpp + DFlash2 | 51 / 133 / 206 | 8/10 | 6/6 | 6/6 | 20/22 |
| Inkling 2 Mini, 32K context | llama.cpp UD-Q4_K_XL + DFlash2 | 120 / 137 / 146 | 9/10 | 4/6 | 6/6 | 19/22 |
| Gemma 4 26B | vLLM NVFP4 | 97 / 100 / 100 | 8/10 | 4/6 | 6/6 | 18/22 |
| Qwen3-4B | vLLM | 144 / 147 / 147 | 8/10 | 1/6 | 3/6 | 12/22 |

Inkling ran with `reasoning_effort: "low"`. The llama.cpp run at its default effort scored 16/22.

What I took from it:

- **A small model can be fast and still be the wrong choice.** Qwen3-4B matches the 26B model's speed and reasoning
  score here, but fails most of the code and half of the extraction items. It stays only as a light helper.
- **Speculative decoding helps structured output most.** With a drafter, Muse writes JSON four times faster than prose.
  A single tok/s figure hides this.
- **More draft tokens is not better.** On llama.cpp, Inkling was faster with 3 draft tokens (120 / 137 / 146) than with
  the drafter's own 7 (99 / 129 / 133). Without a drafter it ran at 94.
- **The serving setup matters, not only the model.** The same model scored 22 and 19 in two setups. The engine and the
  quantization both differ, so this test cannot say which one caused it.

## Long context

Six facts hidden in one long prompt, then a follow-up question. Every completed run found all six.

| Prompt | Setup | First read | Writing speed |
|---|---|---|---|
| 114.6K tokens | 128K window, all weights on the GPU | 82 s | 51 tok/s |
| 114K tokens | 256K window, part of the experts in RAM | 77 s | 46 tok/s |
| 250K tokens | 256K window, part of the experts in RAM | 291 s | 33 tok/s |
| 111K tokens | 1M window, conversation memory in RAM | 93 s | 25 tok/s |

The model is trained for 1M tokens and a 1M window loads, but I run it at 128K: everything stays on the GPU, and a
follow-up on a cached conversation starts in 0.2 s. No prompt above 250K was completed.

## Decision model

Small typed decisions (route this query, is this text an injection, is this command risky) go to a separate small model.
Score on the 120 labelled cases in [`eval/laya_packs_eval.json`](../../eval/laya_packs_eval.json):

| Model | Correct | Time per decision |
|---|---|---|
| Nemotron 3.5 Decision 8B | 109 | 86 ms (GPU) |
| **d3-nano 2B (in use)** | 107 | 28 ms (GPU) |
| d3-mini | 100 | 51 ms (GPU) |
| d3-lite | 99 | 19 ms (GPU) |
| Laya (fallback) | 96 | 511 ms (CPU) |

Nemotron scored two cases higher but needs 7.6 GB of VRAM against 2.8 GB, which does not fit beside the retrieval
services. The policy thresholds were tuned for Laya and left unchanged. The verdicts are advisory: d3-nano allowed one
case labelled `block`.

## Method and limits

[`scripts/bench_model_quality.py`](../../scripts/bench_model_quality.py) grades 22 items automatically: 10 reasoning
questions whose answers are computed by brute force, 6 coding tasks fuzzed against a reference in a sandbox
(`bwrap`), and 6 JSON extractions from messy shop pages.

```bash
python3 scripts/bench_model_quality.py NAME http://127.0.0.1:8000 MODEL_ID --out results.jsonl \
  --extra '{"reasoning_effort": "low"}'
```

- 22 items is a small set. A gap of one or two is noise, not a ranking.
- One coding task (LFU cache) also tested capacity 0 when Qwen, Gemma and Muse ran. I judged that unfair and removed it
  before the low-effort Inkling runs, so those three faced a slightly stricter version.
- These numbers describe one laptop and these quantizations, not the models in general.
