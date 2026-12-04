# AGENTS.md

A cookbook: Claude Code on an always-on EC2 dev box, reached over Tailscale SSH from a laptop or phone, with every API request going through an Agent Vault proxy on a second EC2 instance. An optional Slack bot sends tasks to Claude on the box. `README.md` has every step, in order. Follow it exactly; it doesn't offer alternatives.

## How it works

- `devbox/bashrc.example` sets the machine identity and proxy address, and aliases `claude` to `infisical agent-vault run -- claude`. Claude Code signs in with the person's Claude subscription, so Anthropic isn't brokered
- The proxy runs as a systemd service on its own instance, `proxy/agent-vault-proxy.service`, and the dev box reaches it over the tailnet on port 17323
- `slack-bot/bot.py` runs under `infisical agent-vault run --access-bundle claude-box-bot`. Its Slack API calls go through the proxy with the placeholders in `SLACK_BOT_TOKEN` and `SLACK_APP_TOKEN`. The proxy strips the `Upgrade` header, so the Socket Mode websocket connects to Slack directly. It carries no token
- Each Slack task runs `infisical agent-vault run --access-bundle claude-box -- claude -p`, after removing the bot's own proxy variables, so Claude gets its own session from the `claude-box` bundle. A Slack thread maps to one Claude session

## Failures and their causes

| Symptom | Cause |
| --- | --- |
| `ssh` hangs | The security group's **My IP** rule holds the laptop's IPv6 address but the laptop connects over IPv4. Add the IPv4 address as a second SSH rule |
| `ssh ubuntu@claude-box` times out over Tailscale | The tailnet policy has no grants. Reset it to the default policy |
| Claude runs but GitHub or Jira requests fail without a session in Infisical | The `.bashrc` lines weren't added or sourced, so `claude` isn't the aliased command |
| The bot exits with `invalid_auth` on `apps.connections.open` | The `xapp-` substitution doesn't match `SLACK_APP_TOKEN` exactly, so the proxy passed the placeholder through. The response header `X-Agent-Vault-Decision: passthrough` confirms it |
| `Route POST:/api/v1/agent-vault/proxy/login not found` | The Infisical CLI is older than 0.45.13 |
