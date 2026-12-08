# Local models: what fits, and what the licence allows

UH has no preferred model. This page exists because two facts are easy to lose: what a model costs on
your machine, and what its licence lets you do with it. The first is measured here, on the reference
machine (RTX 3070 Ti, 8 GB), and is worth checking again on yours; the second is not a measurement at
all — it comes from the licence text, sourced section by section at the end.

The **Machine** panel does the sizing for you: it asks UHB for the measured profile, then shows the
largest catalogue entry that fits with a 0.8 GB margin. Nothing downloads without a click on a button
that names the size — and an entry whose measurement is missing carries a « à vérifier » badge and an
unchecked consent box rather than a confident number.

## Why the margin matters

*Two different vintages below. The free-VRAM figure (5.6 GB) and the loaded footprint (6.5 GB) are
historical measurements from the reference machine, not revalidated on 2026-12-08. The on-disk sizes
quoted alongside them (1.1 GB, 4.7 GB) were re-read from `ollama list` that day.*

On a machine with 5.6 GB of VRAM free, `lfm3` (1.1 GB on disk) is recommended rather than
`qwen2.5:7b` (4.7 GB on disk, 6.5 GB once loaded and the margin applied). Recommending the largest
model that *almost* fits is how a turn dies in the middle with an allocation error, so the margin is
deliberate.

## Two models worth knowing on an 8 GB GPU

| Model | On disk | Context | Tools | Measured in UH |
| --- | --- | --- | --- | --- |
| `qwen3:8b` | 5.2 GB | 40 960 | yes | slower, better at reasoning |
| `lfm3` | 1.1 GB | 262 144 | yes (native) | `read_file`, `terminal`, `memory_write` all called correctly in an earlier local test on this machine (not re-run on 2026-12-08), ~1.5 s per turn |

Disk sizes in that table come from `ollama list`, context windows from `ollama show`, both re-read on
2026-12-08; the VRAM figures elsewhere on this page are older, and are dated where they appear.

`lfm3` (Liquid AI, 1.7B) is the cheap option for tool routing: it emits native `tool_calls` through
Ollama's `/api/chat` — the tag carries `renderer lfm3` / `parser lfm3`, which is what converts its XML
calls into JSON. It needs Ollama **0.40.13+**; measured here on 0.40.16 with `ollama pull lfm3`.

```bash
ollama pull lfm3
uh chat --model lfm3 --once "how many lines in notes.txt? use read_file"
uh config set default_model lfm3 --user     # optional, applies to new sessions
```

## The licence is not MIT — read this before monetising

`lfm3` ships under the **LFM Open License v1.0**, not MIT. Liquid describes it as a licence *based on*
Apache 2.0 with a few changes — the important one being §5, *Commercial Use Limitation*.

What §5 says, in its own vocabulary:

- the rights granted *for Commercial Use* are conditioned on You or Your Legal Entity **not exceeding
  the Threshold** (§5(a)). §1 defines the Threshold as *annual revenue of 10 million United States
  dollars ($10,000,000) or more*; §5(b) speaks of a Legal Entity that *exceeds* it. The two wordings
  do not coincide exactly on the boundary value, so this page does not settle what happens at exactly
  $10,000,000 — read §1 and §5 together, and ask Liquid if that is your situation;
- "Legal Entity" aggregates the entities that control, are controlled by, or are under common control
  with you (§1) — affiliates count together;
- commercial use means *any use of the Work for direct or indirect commercial advantage or monetary
  compensation* (§1) — running the model inside a business can qualify even if it does not itself
  generate revenue;
- §5(c) exempts a **Qualified Non-Profit Organization** (501(c)(3) or equivalent) from the Threshold,
  for **Non-Commercial or Research Purposes**. That is the licence's exemption, and it is narrower than
  the marketing copy: Liquid's pricing page advertises research and education as free without a revenue
  limit, which is a statement about their offer, not the text of §5(c);
- redistribution carries its own conditions (§4): ship the licence, keep the attribution notices, mark
  modified files.

Read the authoritative text before relying on any of this — it is a summary, not legal advice:

- licence and FAQ: <https://www.liquid.ai/lfm-license>
- plain-language guide: <https://docs.liquid.ai/lfm/help/model-license>
- the licence file as shipped with the weights:
  <https://huggingface.co/LiquidAI/LFM3-1.7B/raw/main/LICENSE>

Its own model card also says `lfm3` is not meant for agentic coding or long multi-step reasoning — use
it as a router or an extractor, and keep a bigger model for everything else.

That constraint belongs to the model, not to UH: UH is MIT regardless of the model you load. But a
product built on `lfm3` inherits the model's terms, and the threshold is measured against revenue, not
against lines of code.

## Where to look next

- `uh model list` — what Ollama actually has.
- `uh model pull <name>` — download with progress on stderr.
- `docs/ROUTER.md` — the free-provider catalogue, base URLs, and what is verified.
- `uh providers free` — free, OpenAI-compatible providers with the date each fact was checked.
