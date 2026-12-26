# Providers: transport, endpoints, and when each one is used

This page answers one question the README does not: what actually happens on the wire, and under what
conditions a provider is allowed to answer. The free-provider *catalogue* — which providers are
verified, on what date, and why none ships a key — is [docs/ROUTER.md](ROUTER.md); this page is about
the plumbing.

## Who is in the chain

`uh chat` starts from a defined provider order, then applies `UH_ROUTER_PREFER` and drops every entry
it cannot build. A provider whose key (or local server) is absent is **skipped, never attempted** —
and the skip is printed:

```
fallback: ollama -> cloudflare (reason: no local model installed)
```

| # | Provider | Transport | Endpoint | Streaming | Builds only when |
| --- | --- | --- | --- | --- | --- |
| 1 | `ollama` | httpx, **NDJSON** | `POST /api/chat`, `GET /api/tags`, `POST /api/pull` | `stream: true` when a token callback is given | at least one model is installed (Ollama answers `GET /api/tags`) |
| 2 | `cloudflare` | httpx, **SSE** | `POST /v1/chat/completions` on `https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1` | yes | account id **and** API token are both configured |
| 3 | `deepseek` | httpx, **SSE** | `POST /chat/completions` (OpenAI-compatible) | yes | a DeepSeek key resolves |
| 4 | `omnirouter` | httpx, **SSE** | `POST /v1/chat/completions` (OpenAI-compatible) | yes | the gateway's base URL is discoverable |
| 5 | `router` | httpx, **SSE** | `POST /v1/chat/completions` per catalogue entry | yes | the catalogue has at least one usable entry with a key |

A provider you add with `uh providers add <name>` is **not** one of those five: the automatic chain is
built from `ollama`, `cloudflare`, `deepseek`, `omnirouter` and the free router only. Your own provider
is used when you name it — `uh chat --provider <name>` — with the `base_url` and model you stored in
`$UH_HOME/keys.toml`. It speaks the same OpenAI-compatible wire format as the rest.

NDJSON and SSE are not interchangeable: Ollama streams one JSON object per line, the OpenAI-compatible
providers stream `data: {...}` chunks terminated by `data: [DONE]`. `uh/providers/ollama.py` and
`uh/providers/openai_compat.py` are two parsers for that reason, not one with a flag.

## Order, and how to change it

Local first, cloud second. Two knobs change that without editing code:

- `UH_ROUTER_PREFER=local|cloud|auto` (default `auto`) — `cloud` puts the remote entries ahead of
  Ollama. The configured `default_model` only reorders the **cloud** entries; it cannot jump the whole
  chain, which used to make a paid provider answer while a local model was running.
- `--provider <kind>` disables the fallback entirely: one provider, its errors surface as they are.

Model namespaces are not shared, so each entry carries its own default:

| Provider | Default model | Where it comes from |
| --- | --- | --- |
| `ollama` | your configured `default_model`, else the first installed model | `config.toml` |
| `cloudflare` | `@cf/meta/llama-3.3-70b-instruct-fp8-fast` | `uh/providers/cloudflare.py` |
| `deepseek` | `deepseek-flash` | `uh/providers_admin.py` |
| `omnirouter` | `auto/best-free` | `omnirouter_model`, env `UH_OMNIROUTER_MODEL` |
| `huggingface` | what you pass with `--model` | none — a namespace with no safe guess |

The OmniRouter key `omnirouter_fallback_models` (env `UH_OMNIROUTER_FALLBACK_MODELS`) is an opt-in
list of extra models tried, in order, when the configured model answers 404 or 429 before any token.
A switch re-sends the same request — images included — to another upstream behind the gateway; the
chain announces it (`Bascule interne : …`). 401 and post-token failures never retry.

Credentials are resolved environment-first, then `$UH_HOME/keys.toml` (mode 0600), never
`config.toml`: `UH_CLOUDFLARE_API_TOKEN` / the panel's key for Cloudflare, `DEEPSEEK_API_KEY` /
the panel's key for DeepSeek, `UH_OMNIROUTER_API_KEY` then `OMNIROUTE_API_KEY` for the gateway.
The Cloudflare **account id** is not a credential and lives in `config.toml`
(`cloudflare_account_id`) or `UH_CLOUDFLARE_ACCOUNT_ID`.

## Hugging Face: local models without Ollama

`uh/providers/huggingface.py` speaks `POST /v1/chat/completions` and picks its base URL in this order:

1. `UH_HUGGINGFACE_BASE_URL` — any TGI-shaped endpoint;
2. **a local TGI server on `http://127.0.0.1:8080/v1`** if a socket accepts a connection there — no
   account, no token, nothing to install beyond the server itself;
3. the remote **router**, `https://router.huggingface.co/v1`, with a token.

```bash
# local, no account at all
docker run --gpus all -p 8080:80 ghcr.io/huggingface/text-generation-inference \
  --model-id Qwen/Qwen2.5-7B-Instruct
uh chat --provider huggingface --model Qwen/Qwen2.5-7B-Instruct

# remote router: a token, stored by the API-key panel
export HUGGINGFACE_API_KEY=hf_...      # or HF_TOKEN, or the "Hugging Face" row in uh web
uh chat --provider huggingface --model Qwen/Qwen2.5-7B-Instruct
```

Token resolution is `UH_HUGGINGFACE_API_KEY`, then `HF_TOKEN`, then `HUGGINGFACE_API_KEY`, then
`[providers.huggingface]` in `$UH_HOME/keys.toml` (0600). **A provider built for a loopback base URL
needs no token at all** — that is the point of running the model locally, and the code does not ask
for one it will not use.

**Not used, on purpose:** `https://api-inference.huggingface.co/models/<model>`. It is the legacy
per-task API — raw generation, no chat roles, no token streaming — so a chat loop pointed at it looks
configured and fails on the first turn, which is the most expensive kind of bug to find. The old URL
never appears in this codebase.

## Remote access is opt-in, and it asks first

Free tiers routinely keep requests and may train on them, so a remote call is **off by default**.
Three ways to say yes, one to say never:

```bash
uh config set allow_remote true        # persists in $UH_HOME/config.toml (~/.uh by default)
export UH_ALLOW_REMOTE=1               # this shell only
uh --local-only chat ...               # forces local, whatever the config says
```

The first remote call also asks for explicit consent; the answer is recorded as an ISO timestamp in
the user config layer, and `uh router status` shows it (`consent: recorded` / `not recorded yet`). A
non-interactive run refuses rather than guessing. `uh router status` also prints which side of the
line you are on (`router - local-only: no remote call will be made`).

With `UH_ROUTER_PREFER=auto` (the default) or `local`, Ollama stays ahead of the remote entries when a
local model is installed; only `cloud` moves the remote providers in front of it.
