#!/usr/bin/env bash
# Apply the Hermes settings this repo manages to the running container.
#
# Runs on the server (deploy/deploy.sh calls it after `compose up`); also
# usable against a local test container. Every key is written with
# `hermes config set`, which validates the key and leaves config.yaml
# byte-identical when the value is unchanged. The gateway is restarted only
# when config.yaml actually changed.
#
# Keep SETTINGS in sync with docs/homeserver-hermes-architecture.md (모델 배분,
# MCP 서버와 도구, 보안).
#
# Before writing settings it installs each MCP server's locked dependencies
# into /opt/data/<server>/.venv, so the first MCP start does not download, and
# copies this repo's Hermes plugins into /opt/data/plugins and enables them.
# A changed plugin also restarts the gateway (plugins load at startup).
set -euo pipefail

container="${HERMES_CONTAINER:-hermes}"

# The image's init remaps the hermes user to HERMES_UID and fixes /opt/data
# ownership after the container starts. A `docker exec -u hermes` right after
# `compose up` can still run as the image default UID 10000 and fail to write
# /opt/data, so wait until hermes owns /opt/data and can write to it.
wait_for_container() {
  local i
  for ((i = 0; i < 60; i++)); do
    if docker exec -u hermes "$container" sh -c \
      'test "$(id -u)" = "$(stat -c %u /opt/data)" && test -w /opt/data' 2>/dev/null; then
      return 0
    fi
    sleep 1
  done
  echo "configure: container $container not ready after 60s (hermes user cannot write /opt/data)" >&2
  exit 1
}

wait_for_container

# MCP servers under /opt/mcp (bind-mounted from mcp/). Each is a uv project.
MCP_SERVERS=(planner)

for name in "${MCP_SERVERS[@]}"; do
  docker exec -u hermes -w "/opt/mcp/$name" \
    -e UV_PROJECT_ENVIRONMENT="/opt/data/$name/.venv" \
    -e UV_CACHE_DIR=/opt/data/.cache/uv \
    -e UV_PYTHON_DOWNLOADS=never \
    "$container" uv sync --frozen --no-dev --quiet || {
      echo "configure: uv sync failed for MCP server $name" >&2
      exit 1
    }
done

# Hermes plugins under /opt/plugins (bind-mounted from plugins/), as
# "<project>/<package>". Hermes loads user plugins from /opt/data/plugins/<package>
# and runs them in its own process with the image's packages, so the package
# directory is copied as is and nothing is installed.
PLUGINS=(discord-cards/discord_cards)

plugins_changed=false
for entry in "${PLUGINS[@]}"; do
  name="${entry##*/}"
  src="/opt/plugins/$entry"
  dst="/opt/data/plugins/$name"
  docker exec -u hermes "$container" test -f "$src/plugin.yaml" || {
    echo "configure: plugin source $src not found in the container (is plugins/ mounted?)" >&2
    exit 1
  }
  if ! docker exec -u hermes "$container" diff -rq -x __pycache__ "$src" "$dst" >/dev/null 2>&1; then
    docker exec -u hermes "$container" sh -c \
      'set -e; rm -rf "$2" "$2.new"; mkdir -p "$(dirname "$2")"; cp -r "$1" "$2.new"; rm -rf "$2.new/__pycache__"; mv "$2.new" "$2"' \
      sh "$src" "$dst" || {
        echo "configure: failed to install plugin $name" >&2
        exit 1
      }
    plugins_changed=true
    echo "configure: installed plugin $name"
  fi
done

# One "key<TAB>value" per line. Values are YAML literals.
# platform_hints.discord replaces Hermes's built-in Discord hint (which says
# tables are unsupported; the discord_cards plugin draws them) and keeps its
# MEDIA instructions. It is frozen into each session's system prompt: a change
# shows up from the next new session (/new). Rules are described in the design
# doc (Discord 출력 형식). Re-check the built-in hint when upgrading Hermes.
# `append: ""` clears the append text an earlier version of this file stored.
SETTINGS=$(cat <<'EOF'
model.provider	openai-codex
model.default	gpt-6.2-sol
auxiliary.compression.provider	openai-codex
auxiliary.compression.model	gpt-6-luna
auth.adopt_external_logins	false
providers.exaone	{api: "https://api.exaone.ai/v1", key_env: EXAONE_API_KEY, transport: chat_completions, default_model: k-exaone_v2.5, extra_body: {temperature: 1.0, top_p: 0.95}}
fallback_providers	[{provider: exaone, model: k-exaone_v2.5}]
mcp_servers.planner	{command: uv, args: [run, --frozen, --no-dev, python, -m, planner.server], cwd: /opt/mcp/planner, connect_timeout: 120, timeout: 60, env: {NOTION_TOKEN: "${NOTION_TOKEN}", PLANNER_CONFIG: /opt/data/planner/planner.yaml, GOOGLE_TOKEN_FILE: /opt/data/planner/google_token.json, UV_PROJECT_ENVIRONMENT: /opt/data/planner/.venv, UV_CACHE_DIR: /opt/data/.cache/uv, UV_PYTHON_DOWNLOADS: never}}
platform_toolsets.discord	[memory, session_search, planner]
platform_hints.discord	{replace: "You are in a Discord chat with your user, who reads on a phone. Discord renders standard markdown (bold, italic, code blocks, links). You can send media files natively: include MEDIA:/absolute/path/to/file in your response. Images (.png, .jpg, .webp) are sent as photo attachments, audio as file attachments. You can also include image URLs in markdown format ![alt](url) and they will be sent as attachments.\n\nReply formatting:\n- Lead with the answer in one or two sentences.\n- Structured replies (schedules, task lists, comparisons, status reports) are shown as a card: start them with a `## ` title line, optionally with one fitting emoji, and use `### ` for sections. A plain conversational reply has no heading and stays a normal message. Do not use `####` or deeper headings.\n- Markdown tables are supported and are drawn as aligned tables inside the card. Use a table for a comparison (one row per item, one column per attribute). Keep cells short and use at most four columns; put longer text in sentences or bullets.\n- For a schedule, use a table with a time column (`HH:MM~HH:MM`) and a title column, one row per event in time order. The card draws it as a vertical day timeline in which empty rows are free time, so do not add rows for free time unless the user asks for free slots.\n- Copy dates and times exactly as tool results give them, and write time ranges as `HH:MM~HH:MM`.\n- Keep each bullet to one line and each paragraph to three sentences or fewer.\n- Put side notes (assumptions, caveats) on a `-# ` line. Put commands and IDs in backticks, code in fenced blocks with a language tag.", append: ""}
display.platforms.discord.tool_progress	all
EOF
)

config_hash() {
  docker exec "$container" sha256sum /opt/data/config.yaml | cut -d' ' -f1
}

before=$(config_hash)

# Enable plugins before SETTINGS: `plugins enable` may touch saved toolset
# lists, and SETTINGS (platform_toolsets.*) must have the last word.
for entry in "${PLUGINS[@]}"; do
  name="${entry##*/}"
  out=$(docker exec "$container" hermes plugins enable "$name" 2>&1) || {
    echo "$out" >&2
    echo "configure: failed to enable plugin $name" >&2
    exit 1
  }
done

while IFS=$'\t' read -r key value; do
  [[ -z "$key" ]] && continue
  out=$(docker exec "$container" hermes config set "$key" "$value" 2>&1) || {
    echo "$out" >&2
    echo "configure: failed to set $key" >&2
    exit 1
  }
  # `config set` saves unknown keys with only a warning; treat that as an error.
  if grep -q "not a recognized config key" <<<"$out"; then
    echo "$out" >&2
    echo "configure: unknown key $key (fix SETTINGS)" >&2
    exit 1
  fi
done <<<"$SETTINGS"

after=$(config_hash)

if [[ "$before" == "$after" ]] && ! $plugins_changed; then
  echo "configure: no changes"
else
  if [[ "$before" != "$after" ]]; then
    echo "configure: config.yaml changed, restarting gateway"
  else
    echo "configure: plugins changed, restarting gateway"
  fi
  docker exec "$container" hermes gateway restart
fi
