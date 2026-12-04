"""Slack bot that hands tasks to Claude Code on the dev box.

Runs under `infisical agent-vault run --access-bundle claude-box-bot`, so its
Slack requests go through the Agent Vault proxy, which swaps the placeholder
tokens in SLACK_BOT_TOKEN and SLACK_APP_TOKEN for the real ones. Each task starts Claude through the proxy on
its own session from the claude-box bundle, the same way the claude alias does.
"""

import json
import logging
import os
import ssl
import subprocess
import threading

from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler
from slack_sdk import WebClient

# Placeholders, not real tokens. The proxy replaces them with the real tokens,
# so they must match the Slack service's substitutions exactly.
BOT_TOKEN = os.environ.get("SLACK_BOT_TOKEN", "xoxb-AGENTVAULT-BOT")
APP_TOKEN = os.environ.get("SLACK_APP_TOKEN", "xapp-AGENTVAULT-APP")

ALLOWED_USER = os.environ["SLACK_ALLOWED_USER"]
ACCESS_BUNDLE = os.environ.get("CLAUDE_ACCESS_BUNDLE", "claude-box")
WORK_DIR = os.path.expanduser(os.environ.get("CLAUDE_WORK_DIR", "~/work"))
MAX_CHARS = 3500

# The bot's own proxy settings point at the bot's session. Claude gets a
# fresh session from `infisical agent-vault run`, so these are not passed on.
BOT_SESSION_VARS = {
    "HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy",
    "NO_PROXY", "no_proxy", "ALL_PROXY", "all_proxy", "NODE_USE_ENV_PROXY",
    "SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS", "REQUESTS_CA_BUNDLE",
    "CURL_CA_BUNDLE", "GIT_SSL_CAINFO", "DENO_CERT",
    "INFISICAL_AGENT_VAULT_URL", "INFISICAL_AGENT_VAULT_SESSION_TOKEN",
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("slack-bot")

claude_sessions = {}  # Slack thread -> Claude session ID
thread_locks = {}
locks_guard = threading.Lock()


def run_claude(prompt, session_id=None):
    env = {k: v for k, v in os.environ.items() if k not in BOT_SESSION_VARS}
    env["PATH"] = os.path.expanduser("~/.local/bin") + os.pathsep + env.get("PATH", "")
    cmd = ["infisical", "agent-vault", "run", "--access-bundle", ACCESS_BUNDLE, "--",
           "claude", "-p", prompt, "--output-format", "json",
           "--permission-mode", "bypassPermissions"]
    if session_id:
        cmd += ["--resume", session_id]
    os.makedirs(WORK_DIR, exist_ok=True)
    proc = subprocess.run(cmd, cwd=WORK_DIR, env=env, capture_output=True, text=True)
    for line in reversed(proc.stdout.strip().splitlines()):
        if line.startswith("{"):
            data = json.loads(line)
            return data.get("result") or "(no output)", data.get("session_id")
    log.error("claude exited %s: %s", proc.returncode, proc.stderr[-2000:])
    return f"Claude failed (exit {proc.returncode}). Check `journalctl -u slack-bot`.", session_id


def chunks(text):
    return [text[i:i + MAX_CHARS] for i in range(0, len(text), MAX_CHARS)] or [""]


def tls_context():
    # Trust the system CAs (for Slack's websocket, which connects directly)
    # and the proxy's CA (for every Slack API call, which goes through the proxy).
    ctx = ssl.create_default_context(cafile="/etc/ssl/certs/ca-certificates.crt")
    if os.environ.get("SSL_CERT_FILE"):
        ctx.load_verify_locations(cafile=os.environ["SSL_CERT_FILE"])
    return ctx


app = App(client=WebClient(token=BOT_TOKEN, ssl=tls_context()))


def handle(event, say, text):
    if event.get("user") != ALLOWED_USER or not text.strip():
        return
    thread = event.get("thread_ts") or event["ts"]
    with locks_guard:
        lock = thread_locks.setdefault(thread, threading.Lock())
    with lock:
        say(text="Working on it...", thread_ts=thread)
        result, session_id = run_claude(text, claude_sessions.get(thread))
        if session_id:
            claude_sessions[thread] = session_id
        for part in chunks(result):
            say(text=part, thread_ts=thread)


@app.event("message")
def on_message(event, say):
    if event.get("channel_type") == "im" and not event.get("subtype") and not event.get("bot_id"):
        handle(event, say, event.get("text", ""))


@app.event("app_mention")
def on_mention(event, say):
    text = " ".join(w for w in event.get("text", "").split() if not w.startswith("<@"))
    handle(event, say, text)


if __name__ == "__main__":
    log.info("Starting. Answering Slack user %s.", ALLOWED_USER)
    handler = SocketModeHandler(app, APP_TOKEN)
    # The proxy can't carry WebSockets. The websocket URL comes from
    # apps.connections.open, which goes through the proxy with the real app
    # token swapped in. The URL is single-use and the websocket itself
    # carries no token, so it connects to Slack directly.
    handler.client.proxy = None
    handler.start()
