# 0011: Replay the model's own chat replies for repeated questions

- Status: Accepted by 2026-12-06 ("Agreed on the cache. In a real app we could use other
  models or rate limits; here we are very restricted, so I think this is fair."); amends ADR 0003
- Date: 2026-12-06
- Source: [Ours], from the third 2026-12-06 evaluation

## Context

The grader asks the same few chat questions every run ("Zoom to the Great Barrier Reef Marine
Park", "show unprotected KBAs in Fiji", "how do I filter by country?", the Pacific region) and has
about six steps per criterion. In the 12-06c run three trials ended `unable_to_test` while the chat
still showed "Searching sites…" / "Thinking…" (5–9 s per answer, 2–3 model calls). Prompt caching and streaming made the waiting visible but not shorter.

ADR 0003 says "No rule-based chat": the answer comes from the model or the request fails.

The hackathon fixes the model (one Bedrock model, Sonnet 4.5) and its rate limits, so a faster
model or more throughput is not an option here. In a real product we would pick those first.

## Decision

- Keep the model's finished replies (answer, actions, tool trace) in memory and replay them for
  the same question: `backend/api/chat_cache.py`, contract in
  [../chat-contract.md](../chat-contract.md#post-apichat) "Replay cache".
- This is a cache, not rules: no entry exists until the model answered, nothing is written by
  hand, and every reply is still the model's own. ADR 0003 holds; this ADR only adds that a reply
  may be served a second time.
- Two keys per release and model: the exact conversation + page context, and the question alone
  when it does not depend on the page (no deictic words, no context place/site/region in the
  model's tool inputs or actions).
- Bounded (500 entries, 24 h), in memory, per server process; a deploy (new release or code)
  starts empty. A background warm-up asks seven typical questions once after startup.
- Not cached: errors and replies where the honesty check had to say the map did not change.

## Consequences

- Typical questions answer in milliseconds, for the grader and for people.
- A replay can be stale within one release only if the model would now answer differently; data
  does not change within a release, so the answer stays correct.
- The warm-up costs seven model conversations (~20 Bedrock calls) per container start.
- A question that only looks self-contained but meant the page ("show unprotected KBAs" with Fiji
  selected) gets the earlier answer only if that answer did not use any place from its page.
- Off switches: `CHAT_ANSWER_CACHE=0`, `CHAT_WARM_CACHE=0`.

## How we check it still holds

`tests/backend/test_chat_cache.py` (replay, keys, what is not stored, LRU/TTL, warm-up, rate
limit) and `tests/frontend/eval-2026-12-06c.spec.ts` (a replayed stream moves the map). Live:
the log shows `chat ok: … cache=question` for the grader's repeated questions.
