# LumiBot Trading Skills

Build, backtest, and run trading bots with **Claude Code**, **Codex**, **Cursor**, and **70+ coding agents** using [LumiBot](https://github.com/Lumiwealth/lumibot), the free open-source Python trading framework.

Ask your AI in plain English to build a strategy, backtest it on real market data, inspect the full trade table and tear sheet, and catch backtest bugs before risking a dollar. Works across **stocks, ETFs, options, futures, crypto, prediction markets, and AI trading agents**.

- **Zero signup required** for local Python backtesting with Yahoo Finance or your own broker keys
- **1-command install** for Claude Code, Codex, and Cursor
- **Optional free BotSpot MCP** for hosted cloud backtests, live broker connections, and low-cost scheduled bots

---

## Install in One Command

### Claude Code

```bash
claude plugin marketplace add Lumiwealth/lumibot-trading-skills
claude plugin install lumibot-trading-skills@lumiwealth
```

Or inside an active Claude Code session:

```text
/plugin marketplace add Lumiwealth/lumibot-trading-skills
/plugin install lumibot-trading-skills@lumiwealth
```

### Codex, Cursor, Claude Code & 70+ Agents

Using the [skills](https://skills.sh) CLI (Node 22+):

```bash
npx skills add Lumiwealth/lumibot-trading-skills
```

Add `-g` to install globally, or `-a codex` / `-a cursor` / `-a claude-code` to target a single agent.

### Manual Install for Codex (`~/.agents/skills`)

```bash
git clone https://github.com/Lumiwealth/lumibot-trading-skills.git
mkdir -p ~/.agents/skills
cp -R lumibot-trading-skills/skills/* ~/.agents/skills/
```

Restart Codex if the skills do not appear immediately.

---

## 60-Second Quick Start

1. **Install** the skills with one command above.
2. **Prompt your AI:**
   > *"Build a momentum rotation strategy for SPY, QQQ, and GLD using LumiBot, backtest it over the last 12 months on Yahoo data, and show me the full trade table, Sharpe ratio, and max drawdown."*
3. **Run locally:**
   ```bash
   pip install lumibot
   python your_strategy.py
   ```
4. **Go live or paper trade** on Alpaca, Interactive Brokers, Charles Schwab, Tradier, Tradovate, TopstepX, Kalshi, or 100+ CCXT crypto exchanges. Full docs: [lumibot.lumiwealth.com](https://lumibot.lumiwealth.com).

---

## Included Trading Skills

| Skill | What It Teaches Your AI Agent |
| --- | --- |
| `strategy-building-core` | Writing clean, production-safe LumiBot strategies and preventing look-ahead bias or silent backtest lies. |
| `backtest-rescue` | Diagnosing failed, slow, or zero-trade backtests directly from logs, fills, and artifacts. |
| `lumibot-api-reference` | Exact LumiBot method signatures, lifecycle hooks, order types, and working starter templates. |
| `stock-etf-strategies` | Moving averages, breakouts, mean reversion, sector rotation, and portfolio rebalancing. |
| `lumibot-options-helper` | Covered calls, the wheel, credit/debit spreads, iron condors, and multi-leg option chains. |
| `lumibot-indicators-and-charting` | Computing SMA, RSI, MACD, Bollinger Bands, and plotting custom overlays on backtest charts. |
| `lumibot-ai-agents` | Building multi-agent AI trading teams and fast `self.agents.decide()` strategies. |
| `fast-lumibot-strategies` | Optimizing slow scanners, bar-cadence backtests, and safe order handling. |
| `using-botspot-mcp` | Connecting the free BotSpot MCP server for hosted cloud backtests, market data, and deployments. |

Each skill folder includes a focused `SKILL.md` and on-demand `references/` guides so your agent loads deep API details only when needed.

---

## Upgrade to Hosted Cloud Backtests & Live Bots (Free BotSpot MCP)

Skip local Python setup, broker boilerplate, and market data plumbing by connecting the free **BotSpot MCP** server (`https://mcp.botspot.trade/mcp`). Installing this Claude Code plugin automatically registers the remote BotSpot MCP server via `.mcp.json`, or connect directly from any CLI:

**Claude Code CLI (add + sign in with BotSpot OAuth, no API key required):**

```bash
claude mcp add --transport http --scope user botspot https://mcp.botspot.trade/mcp
claude mcp login botspot
```

**OpenAI Codex CLI (auto-starts BotSpot OAuth sign-in):**

```bash
codex mcp add botspot --url https://mcp.botspot.trade/mcp
```

Then try your first prompt: *"Show my BotSpot account and backtest a 20/50 SMA crossover on SPY over the last 12 months."*

Learn more or explore live community bots at [botspot.trade/agents](https://botspot.trade/agents?utm_source=github&utm_medium=readme&utm_campaign=lumibot_trading_skills). Every live or paper deployment requires explicit approval on `botspot.trade` before any order can be placed.

---

## Important Notes

- These skills teach AI coding agents how to write trading code. They are not financial or investment advice.
- Historical backtests do not guarantee future performance. Always test on a paper account before trading real capital.

## Verification & Publishing Architecture

```bash
python3 tests/test_skills_layout.py
python3 -m unittest discover -s tests
```

*(Maintainer note: `skills/` and `catalog.json` are synced from the canonical public BotSpot authoring-agent skills after privacy and parity checks. `public-name` aliases map MCP discovery names to canonical skill folders.)*

## License

MIT. See [LICENSE](LICENSE).
