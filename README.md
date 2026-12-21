# uteka-mcp

MCP server that lets your AI agent prepare cart with medications for you.

## Installation

```
git clone https://github.com/vabaldin/uteka-mcp.git
cd uteka-mcp
uv sync --locked
uv run --locked playwright install chromium
codex mcp add uteka -- "$PWD/.venv/bin/uteka-mcp"

mkdir -p "$HOME/.codex/skills/uteka"
cp skills/uteka/SKILL.md "$HOME/.codex/skills/uteka/SKILL.md"
```

Start a new Codex session and try:

> $uteka Найди парацетамол 500 мг, таблетки, 20 шт., и добавь в корзину. Если есть несколько подходящих вариантов, покажи их мне.

## Security

Only tools exposed to AI agent:

- `search_medication(query, limit=8)` 
- `add_to_cart(product_url)`

After the work is done, link to card is provided to user by the agent and the user signs in in their browser and confirms purchase manually.
There are no techical possibility for the agent to order anything or read user's personal data.

## License

This project is served under the MIT license.

