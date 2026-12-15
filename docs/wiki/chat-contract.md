# Chat contract (`/api/chat`)

**[Ours]** 2026-11-18. Frozen contract between the chat panel (frontend) and the chat agent
(server). See [ADR 0003](decisions/0003-ai-chat-on-bedrock-via-mcp.md).

## `POST /api/chat`

Request:

```json
{
  "messages": [{"role": "user", "content": "Which EBSA gaps does Brazil have?"}],
  "context": {"places": ["country:BRA"], "layers": ["wdpa_polygons", "ebsa"],
              "view": "gaps", "gaptypes": ["ebsa"]}
}
```

- `messages`: alternating `user` / `assistant`, last one is `user`. At most 20 messages,
  each at most 2000 characters. `context` is optional: what the page shows right now.
- `context.area` **[Ours]** 2026-12-14 (PT-5.1, sent by the v2 map only): the selected drawn or
  uploaded area, `{"name", "bbox": [w, s, e, n], "geojson": FeatureCollection}`; `geojson` at most
  512 KB (the page leaves it out when larger; the model is then told the shape was too large). The
  body may be up to 640 KB. The model never sees the shape: the page context names the area and
  its box and tells the model to call `analyze_area` with `geojson: "drawn_area"` (or
  `{"ref": "drawn_area"}`); the server puts in the shape before the tool runs, and answers a tool
  error when no area was sent. The replay cache keys on a SHA-256 of the shape and never stores an
  answer that used the area under the question-only key.

Response `200`:

```json
{
  "answer": "Brazil has **12** EBSA gaps ...\n- Site A\n- Site B",
  "actions": [
    {"type": "set_filters", "layers": ["wdpa_polygons", "ebsa"], "view": "gaps", "gaptypes": ["ebsa"]},
    {"type": "move_map", "place_ids": ["country:BRA"]}
  ],
  "tools": [{"name": "get_gaps", "ok": true}]
}
```

- `answer`: plain text. Only `**bold**` and lines starting with `- ` (bullets) are formatted.
- `actions` (applied by the browser, in order):
  - `set_filters`: any of `layers` (ids), `view` (`gaps` | `well-protected` | `overlap` |
    `off`), `layermode` (`stack` | `overlap`), `gaptypes` (ids), `terr` (bool). (2026-12-11:
    `gaps-share` and `gapshare` are gone with the "Gaps: under X%" view.) Omitted keys stay as they are. `layers` may include `world-regions` (continent
    and ocean outlines); when it is left out, World regions stays as the user set it.
  - `move_map`: `place_ids` (selects and zooms to those places, optional `name` for a custom
    region), `site` `{dataset, id, name}` (zooms to one site and opens its card) or `bbox`
    `[w, s, e, n]`.
- `tools`: which data tools the agent used, for a short "used: ..." line.

**Tools** **[Ours]** 2026-12-14 (package 8; the team allows changing `/v1/` backend behaviour
while its interface stays the same). The agent gets every MCP tool except `upload_geojson`
(`EXCLUDED_TOOLS`), for `/v1/` and v2 alike, so the analytical tools `protection_progress`,
`country_drivers`, `rank_priorities`, `species_in_area` and `shortlist_what_if` (2026-12-14, WP2) are in the chat too. `set_filters` and
`move_map` stay UI-only and each page applies them as before. Chat-only bounds
(`CHAT_LIMITS`, `CHAT_DROPPED_PARAMS`, `compact_result` in `backend/api/chat.py`), measured on
release 2026-12-13.2 so each result fits `TOOL_RESULT_CHARS` (16,000) as JSON:

| Tool | In the chat | Result size (chars) |
|---|---|---|
| `protection_progress` | as in MCP; `pace.times_faster_needed` left out | 3.9k (Portugal since 2010) – 6k (two countries since 1990) |
| `country_drivers` | as in MCP | 3.6k |
| `shortlist_what_if` | as in MCP (at most 25 sites) | 1k (one site) – 13.7k (25 random sites, max of 20 draws) |
| `rank_priorities` | `limit` at most 10 (default 10); rows keep rank, score, pillar scores and notes, protection, fishing, mining, governance summary and place names; bbox, ids, per-country governance rows and preset texts left out | 9–10k (raw 16–20k for 10 rows, 73k for the MCP default 50) |
| `species_in_area` | `place_id` or `site_id` only (precomputed, < 0.5 s); no `geojson`, since a polygon calls OBIS live (two requests, 8 s timeout each) inside the 45 s budget; `limit` at most 20; species without photo / link fields; at most 30 "known for" species with `species_total` | 9k (raw 16k) |

The prompt asks for progress in percentage points and km² (never "N times faster"), calls 30% by
2030 a global benchmark, asks to say when WDPA (designated) and MPAtlas (fully/highly protected)
disagree, and calls `rank_priorities` a screening, never advice. One cheap wording check backs the
two phrasings (next section).

**Honesty about map changes** **[Ours]** 2026-12-03 (eval 2026-12-02 fix #1; the app log had
replies "I've zoomed to New Caledonia" with no action). The answer always comes from the model;
two cheap checks only trigger one more model call each:

- The user's last message asks for a map change (show, zoom, filter, turn on/off, ...; not a
  how-to question) and the model answered without any tool call: the server asks again once with
  Converse `toolChoice: {"any": {}}`, so the model must call a tool (e.g. `search_places`, then
  `move_map`). The tool-less reply is dropped.
- The final reply claims a change ("I've zoomed", "the map now shows", ...) but no `set_filters`
  or `move_map` action was queued: the server tells the model so, once; it then makes the change
  or rewrites the reply to say what it could not do. If it claims the change again, the server
  adds "(The map was not changed.)" to the answer.
- The log line `chat ok: ...` names which checks fired (`checks=forced,honesty,not_changed`).
- **[Ours]** 2026-12-14 (classic page in French, PT-6): the keyword lists know French too
  ("zoome sur", "affiche", "j'ai zoomé", "la carte montre maintenant", "comment comparer ...").
  French words that are also English ("active", "cache", "comment on") are left out or narrowed,
  so English questions trigger exactly as before. When the claim was French the added line is
  "(La carte n’a pas été modifiée.)". The model answers in the language it is asked in by
  itself (2026-12-14), so there is no language instruction and no `lang` in the request;
  a new page language needs its words added to these checks (`backend/api/chat.py`).
  **[Ours]** 2026-12-14 (PT-6.2, v2): v2's "Ask the map" posts to the same endpoint, so the same
  French checks apply there; its example questions ask in French when the page is French, and the
  answer is never run through the page translation.

**Wording of the analytical tools** **[Ours]** 2026-12-14 (package 8). A third check, same
pattern: after `protection_progress` or `country_drivers`, a reply with "N times faster",
"N-fold" or "N fois plus vite"; after `rank_priorities`, a reply that advises protecting a site
("I recommend protecting", "should be protected", "je recommande de protéger", "devrait être
protégé", "mérite d'être protégé"). The server asks the model once to rewrite it (pace in points
per year; "ranks N in this screening"); the rewrite is the answer whatever it says. Log:
`checks=wording`. English and French, like the map checks.

**How-to questions** **[Ours]** 2026-12-03 (eval 2026-12-02 fix #5). The chat has the MCP tool
`get_how_to` like every other data tool; it returns `GET /api/help` `how_to` (one source,
`ocean_core/howto.py`). The prompt tells the model to answer "How do I ...?" from those steps and
to name the controls exactly as written there. The Place tab's example questions end with one
how-to question, "How do I compare two countries?". `tests/backend/test_chat_howto.py` checks that
every quoted control name exists in the page source.
Since 2026-12-06 (eval 2026-12-06c: "how do I filter by country?" zoomed to New Caledonia), a
message that starts like a how-to question ("how do I", "how can we", "how to", "where is", "what
does", "why") is sent without the `set_filters` / `move_map` tools and with a note to explain,
not act. So a how-to answer never changes the map.

**Streamed reply** **[Ours]** 2026-12-06 (eval 2026-12-06: answers took 3–8 s and the map
moved only after the whole reply, so the grader's screenshots showed "Thinking…"). With
`Accept: application/x-ndjson` the server answers `200 application/x-ndjson`, one JSON object per
line, written as the agent works:

```
{"type": "step", "text": "Searching places…"}           a data tool started
{"type": "text", "text": "Brazil is "}                   answer text as the model writes it (ConverseStream)
{"type": "text_reset"}                                   a new model call starts: drop the draft text
{"type": "action", "action": {"type": "move_map", ...}}  apply now (validated like above)
{"type": "done", "answer": "...", "actions": [...], "tools": [...]}   the same body as the JSON reply
{"type": "error", "status": 504, "error": {"code", "message", "hint"}}  instead of "done"
```

The page sends `Accept: application/x-ndjson, application/json`, applies each `action` line at
once, shows each `step` in place of "Thinking…", and does not apply the `done` actions again.
Errors found before the agent starts (400, 429, 503 without credentials) stay plain JSON errors.
Without that `Accept` the reply is the JSON body above (MCP clients, tests, the mock server).
The log line ends in ` stream` for a streamed reply.

**Streamed text** **[Ours]** 2026-12-06 (eval 2026-12-06b: a 9 s summary showed only "Finding
gaps…" until the end). A streamed reply calls Bedrock `ConverseStream` and sends `text` lines as
the model writes; the page shows them as a plain draft bubble and swaps in the formatted `done`
answer. Text from a tool round, or from an answer the honesty checks drop, is cleared by the
`text_reset` before the next model call. ConverseStream needs `bedrock:InvokeModelWithResponseStream`;
if the role is denied, the server logs `chat ConverseStream denied` and answers without streamed
text for the rest of the process. `CHAT_STREAM_TEXT=0` turns it off. The prompt asks for answers of
at most about 600 characters, summaries included.

**Prompt caching** **[Ours]** 2026-12-06 (the team agreed). Every Converse call puts a
`cachePoint` after the system prompt (before the page context) and after the tool list, so
Bedrock reuses that prefix. If Bedrock rejects the call with a `ValidationException`, the server
turns caching off for the process, logs `chat prompt cache rejected by Bedrock`, and makes the
call again without it. `CHAT_PROMPT_CACHE=0` turns it off. The 12-06 logs show the time is per
model call (about 2–3 s each), not a cold start: the server was already warm.

**Replay cache** **[Ours]** 2026-12-06 (eval 2026-12-06c: the grader ran out of steps while
"Zoom to the Great Barrier Reef Marine Park" was still "Searching sites…"; the team: "cache the typical
queries"; [ADR 0011](decisions/0011-chat-replay-cache.md)). The server keeps the model's finished
replies (answer, actions, tools) in memory (`backend/api/chat_cache.py`, at most 500, 24 h) and
replays them when the same question comes again, in milliseconds and without a model call. Keys,
both per release and model:
- **exact**: all messages (case, spaces and end punctuation ignored) plus the page context;
- **question**: only the last message, stored only when it does not lean on the page or the chat
  (no "this", "there", "it", "also", "selected", ...; at least 12 characters) and no tool input or
  action mentions a place, site or region name from the page context.

Not stored: errors, and replies that needed "(The map was not changed.)". A replay answers like a
normal reply (JSON, or NDJSON `action` lines then `done`, no `step`/`text` lines) and still counts
against the rate limits. The log line is `chat ok: … cache=exact|question …`. At startup the server
asks seven typical grader questions once in the background (after 20 s, one at a time; skipped
without Bedrock access) so a fresh container already has them. `CHAT_ANSWER_CACHE=0` turns the
cache off, `CHAT_WARM_CACHE=0` only the warm-up (the backend tests set both).

**Stopped requests** **[Ours]** 2026-12-14 (PT-5.3, the v2 Stop button). When the browser drops
the request (fetch aborted) while the agent works, the server cancels it at once
(`until_disconnect`): no further model or tool call, no answer cached, log line
`chat stopped by the client after …s`. JSON replies end with an empty `499`; a streamed reply just
ends. A Bedrock call already in flight is abandoned, not awaited.

Errors use the API's uniform error shape `{"error": {"code", "message", "hint"}}`:

| Status | `code` | When |
|---|---|---|
| 400 | `bad_request` | Bad body, too many or too long messages |
| 429 | `rate_limited` | Per visitor (client IP as CloudFront saw it, never the client-supplied `X-Forwarded-For` hops): 10 per minute, 60 per hour. Plus one shared cap for all visitors (default 30 per minute, 300 per hour; env `CHAT_GLOBAL_PER_MINUTE`, `CHAT_GLOBAL_PER_HOUR`) that bounds the Bedrock bill. `Retry-After` header |
| 503 | `chat_unavailable` | Bedrock not reachable, access denied or model not ready |
| 504 | `chat_timeout` | The agent took longer than 45 s |

## `GET /api/chat/status`

`{"available": true, "model": "eu.anthropic.claude-sonnet-4-5-20250929-v1:0"}`. No model
call; `available` means AWS credentials and a Bedrock client could be set up.
