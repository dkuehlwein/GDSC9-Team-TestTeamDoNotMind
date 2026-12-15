# 0003: The chat is an AI agent on Bedrock that uses our MCP tools

- Status: Accepted. Task role exists since 2026-11-18; server side built, not yet deployed
- Date: 2026-11-14 (updated 2026-11-18)
- Source: [Ours]

## Context

Milestone 2026-11-14 adds four Chat must-haves: insights and calculations, querying data
by conditions, changing the site's filters, and moving the map. We need a model to answer
free text. Checked 2026-11-14:
- Our participant SSO role can call Bedrock (`bedrock-runtime converse` on
  `eu.anthropic.claude-sonnet-4-5-20250929-v1:0` answered). Anthropic and inference profiles
  are listed in eu-west-3.
- The ECS task has **no task role** (`taskRoleArn: null`), and we can't add one
  (`iam:PassRole` is denied). So the deployed server cannot call Bedrock yet.

- Update 2026-11-18: the organizers now let us create our own task role.
  `participant-app-task` (Bedrock invoke on this one model only) is attached to task
  definition `hk-core-participant-app:2`. See the last section of
  [../infrastructure.md](../infrastructure.md).

## Decision

- **No rule-based chat.** We don't build anything we would throw away.
  (2026-12-06: a repeated question may get the model's own earlier reply again, see
  [0011](0011-chat-replay-cache.md); still no hand-written answers.)
- The chat is a tool-using agent: the server calls Bedrock `Converse` with the **same MCP
  tools** we already expose at `/mcp` (`search_places`, `list_datasets`, `get_indicators`,
  `get_gaps`, `get_quality_report`, `compare_places`, `explain_indicator`, `map_link`).
  One tool definition serves external agents and our own chat.
- Two UI-only tools are added for the in-page chat: `set_filters` (layers, categories,
  important-area types, gaps mode) and `move_map` (place or bbox). The server returns them
  as actions; the browser applies them through the same URL state the links use.
- Endpoint: `POST /api/chat` and `GET /api/chat/status`, frozen in
  [../chat-contract.md](../chat-contract.md). When Bedrock can't be reached (no credentials,
  access denied, model not found, throttled) it answers `503 chat_unavailable`, and the chat
  panel says so. No fake answers.
- Built 2026-11-18 in `backend/api/chat.py`: toolSpecs are generated from fastmcp's tool
  list (`upload_geojson` excluded) and tools run in-process through `mcp.call_tool`, so there
  is no second copy of the tool logic. `set_filters` / `move_map` arguments are checked
  against the release; unknown ids go back to the model as tool errors. At most 6 tool
  rounds and 45 s per request. Model from `CHAT_MODEL_ID`, region eu-west-3. In-memory rate
  limit per visitor IP. Only message lengths are logged.
- boto3 is imported on first chat use: about +21 MB RSS (import about 10 MB, client about
  10 MB), measured locally 2026-11-18.

## Consequences

- The agent loop goes live with the next deploy, because the task role is already attached.
  A real call from the task is only proven once it is deployed.
- The rate limit is per task and resets on restart. That's fine for one task, not for many.
- Cost: each chat turn is a few Bedrock calls; it counts against the AWS budget.
- The chat can't do anything an MCP client can't, so evaluator agents and the UI chat give
  the same numbers.

## How we check it

- Playwright: the chat panel opens, sends a question, and shows either an answer or the
  `chat_unavailable` message, never a blank.
- Once live: test questions from [../test-questions.md](../test-questions.md) through the
  chat, and a check that "zoom to Brazil" changes the map and "show only EBSA gaps" changes
  the filters.
