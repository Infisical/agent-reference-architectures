# Claude Code on a remote dev box with Infisical Agent Vault

Every file and command from the video. Claude Code runs on an always-on EC2 dev box, and every request it makes to GitHub, Jira, or any other API goes through an Agent Vault proxy that adds the real credentials. The tokens never touch the dev box.

- `devbox/bashrc.example`: environment variables and the `claude` alias for the dev box
- `proxy/agent-vault-proxy.service`: systemd service for the proxy
- `slack-bot/`: optional Slack bot that sends tasks to Claude on the dev box

```mermaid
flowchart LR
    laptop["Laptop / VS Code"]
    phone["Phone / Termius"]
    slack_user["Slack"]

    subgraph tailnet["Tailscale tailnet (no public SSH)"]
        subgraph devbox["EC2: claude-box"]
            claude["Claude Code<br/>(placeholder tokens only)"]
            bot["Slack bot"]
        end
        subgraph proxybox["EC2: av-proxy"]
            proxy["Agent Vault proxy :17323"]
        end
    end

    infisical["Infisical<br/>access bundles + credentials"]
    github["GitHub"]
    jira["Jira"]
    slack_api["Slack API"]

    laptop -- "Tailscale SSH" --> devbox
    phone -- "Tailscale SSH" --> devbox
    slack_user -- "message" --> slack_api
    bot -- "runs" --> claude
    claude -- "API requests" --> proxy
    bot -- "API requests" --> proxy
    infisical -- "real credentials" --> proxy
    proxy -- "real token added" --> github
    proxy --> jira
    proxy --> slack_api
    slack_api -. "events over Socket Mode websocket (no token)" .-> bot
```

Docs: [Agent Vault](https://infisical.com/docs/documentation/platform/agent-vault/overview)

## Build the dev box

1. aws.amazon.com → **Create an AWS Account** (or sign in) → AWS console.
2. Top right: pick a region close to you (I'm using `us-east-1`).
3. Search bar → **EC2** → **Launch instance**.

4. Name: `claude-box`.
5. AMI: **Ubuntu** → Ubuntu Server 26.04 LTS (x86).
6. Instance type: `m7i.xlarge`.
7. Key pair: **Create new key pair** → name `claude-box` → RSA, `.pem` → **Create** (the file downloads).
8. Storage: 50 GiB gp3.

9. Network settings → **Create security group** → **Allow SSH traffic from** → **My IP**.
10. **Launch instance**. Open the instance and copy its **Public IPv4 address**.

11. On your laptop:
    ```bash
    mv ~/Downloads/claude-box.pem ~/.ssh/
    chmod 400 ~/.ssh/claude-box.pem
    ssh -i ~/.ssh/claude-box.pem ubuntu@<public-ip>
    ```

12. tailscale.com → **Get started** → sign in → install Tailscale on your laptop and log in.
13. On the EC2 box:
    ```bash
    curl -fsSL https://tailscale.com/install.sh | sh
    sudo tailscale up --ssh --hostname claude-box
    ```
    Open the login link it prints and approve the device.
14. From your laptop, in a new terminal:
    ```bash
    ssh ubuntu@claude-box
    ```

15. EC2 → **Instances** → `claude-box` → **Security** tab → click its security group → **Edit inbound rules** → **Delete** each SSH rule → **Save rules**.

16. VS Code → Extensions → install **Remote - SSH**.
17. Command Palette → **Remote-SSH: Connect to Host...** → `ubuntu@claude-box`.
18. Open a terminal in VS Code. It's running on the dev box.

19. On the dev box:
    ```bash
    sudo apt-get update && sudo apt-get install -y tmux git gh
    curl -fsSL https://claude.ai/install.sh | bash
    ```
20. Start tmux:
    ```bash
    tmux new -s claude
    ```

21. In tmux:
    ```bash
    claude
    ```
    Pick **Claude account with subscription** → open the login link on your laptop → approve → paste the code back into the terminal.
22. Quit Claude with `/exit`. Detach from tmux with `Ctrl-b d`. Reattach later with `tmux attach -t claude`.

## Build the proxy

1. app.infisical.com → **Sign up** (or log in).

2. **Projects** → **Add New Project** → type **Agent Vault** → name `claude-box` → **Create**.

3. **Proxies** → **Create Proxy** → name `claude-box-proxy` → leave **Traffic Policy** on **Any host** → **Create**.
4. Copy the proxy token from the **Proxy Token** dialog. It's shown once.

5. EC2 → **Launch instance**:
   - Name: `av-proxy`
   - AMI: Ubuntu Server 26.04 LTS (x86)
   - Instance type: `t3.small`
   - Key pair: `claude-box`
   - Network settings → **Create security group** → **Allow SSH traffic from** → **My IP**
   - **Launch instance**
6. SSH in with its public IP:
   ```bash
   ssh -i ~/.ssh/claude-box.pem ubuntu@<proxy-public-ip>
   ```

7. On the proxy box:
   ```bash
   curl -fsSL https://tailscale.com/install.sh | sh
   sudo tailscale up --ssh --hostname av-proxy
   ```
   Approve the device, then delete the SSH rule from the `av-proxy` security group, the same as before.
8. Note the proxy box's tailnet IP for later:
   ```bash
   tailscale ip -4
   ```

9. On the proxy box:
   ```bash
   curl -1sLf 'https://artifacts-cli.infisical.com/setup.deb.sh' | sudo -E bash
   sudo apt-get install -y infisical
   ```

10. On the proxy box:
    ```bash
    sudo mkdir -p /etc/infisical
    echo 'INFISICAL_AGENT_VAULT_PROXY_TOKEN=<proxy-token>' | sudo tee /etc/infisical/agent-vault-proxy.env > /dev/null
    sudo chmod 600 /etc/infisical/agent-vault-proxy.env
    ```

11. On the proxy box, create the service file (also in the repo as `proxy/agent-vault-proxy.service`):
```bash
sudo tee /etc/systemd/system/agent-vault-proxy.service > /dev/null <<'EOF'
[Unit]
Description=Infisical Agent Vault proxy
After=network-online.target tailscaled.service
Wants=network-online.target

[Service]
EnvironmentFile=/etc/infisical/agent-vault-proxy.env
ExecStart=/usr/bin/infisical agent-vault proxy --domain https://app.infisical.com
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
```
12. Start it now and at every boot, and watch the logs:
    ```bash
    sudo systemctl daemon-reload
    sudo systemctl enable --now agent-vault-proxy
    journalctl -u agent-vault-proxy -f
    ```
13. Infisical → **Proxies**: `claude-box-proxy` shows as healthy.

## Connect GitHub and Jira

1. github.com → profile picture → **Settings** → **Developer settings** → **Personal access tokens** → **Fine-grained tokens** → **Generate new token**.
   - Repository access: **Only select repositories** → your demo repo
   - Permissions: **Contents**, **Pull requests**, **Issues**: Read and write
   - **Generate token**, copy it.

2. id.atlassian.com → **Security** → **Create and manage API tokens** → **Create API token** → name `claude-box` → copy it.

3. Infisical → `claude-box` project → **Access Bundles** → **Create Access Bundle** → name `claude-box` → **Create Access Bundle**.

4. Open the `claude-box` bundle → **Add Service** → **Create New Service** → **GitHub** template (or **Custom HTTP API**):
   - Name: `github`
   - Hosts: `api.github.com`, `github.com`, `uploads.github.com`, `raw.githubusercontent.com`
   - Credential: **Basic**, username `x-access-token`, password = your GitHub token
   - **Add Service**

5. **Add Service** → **Create New Service** → Jira:
   - Name: `jira`
   - Host: `<your-site>.atlassian.net`
   - Credential: **Basic**, username = your Atlassian email, password = your Atlassian API token
   - **Add Service**

6. Infisical → `claude-box` project → **Access Control** → **Machine Identities** → **Add Machine Identity** → **Create New** → name `claude-box`, Role **Member** → **Create**.
7. On the identity's page → **Universal Auth** → copy the **Client ID** → **Add Client Secret** → copy the client secret.
8. **Access Bundles** → `claude-box` → **Options** → **Manage Access** → **Grant Access** next to the `claude-box` identity.
9. Copy the project ID from the project's settings.

10. On the dev box:
    ```bash
    curl -1sLf 'https://artifacts-cli.infisical.com/setup.deb.sh' | sudo -E bash
    sudo apt-get install -y infisical
    ```

11. On the dev box, add these to the end of `~/.bashrc` (also in the repo as `devbox/bashrc.example`):
```bash
cat >> ~/.bashrc <<'EOF'
export INFISICAL_UNIVERSAL_AUTH_CLIENT_ID=<client-id>
export INFISICAL_UNIVERSAL_AUTH_CLIENT_SECRET=<client-secret>
export INFISICAL_AGENT_VAULT_PROJECT_ID=<project-id>
export INFISICAL_AGENT_VAULT_ACCESS_BUNDLE=claude-box
export INFISICAL_AGENT_VAULT_PROXY_ADDRESS=<proxy-tailnet-ip>:17323
export GH_TOKEN=ghp_agentvaultplaceholder000000000000000
alias claude='infisical agent-vault run -- claude'
EOF
source ~/.bashrc
```

12. On the dev box, open the `claude` tmux session (this creates it if it's gone):
    ```bash
    mkdir -p ~/work
    tmux new -A -s claude
    ```
    In tmux, load the new `.bashrc` and start Claude:
    ```bash
    source ~/.bashrc
    cd ~/work
    claude
    ```
13. Prompt: `Clone <owner>/<repo>, pick up <JIRA-KEY>, fix it, open a PR, and comment the PR link on the ticket.`

14. Infisical → **Sessions** → the session for this run → **View Session Logs**.

## Phone

1. Install the Tailscale app on your phone and log in with the same account.
2. Install Termius → **New Host** → address `claude-box`, username `ubuntu` → **Save** → connect.
3. In Termius:
   ```bash
   tmux attach -t claude
   ```

## Slack

1. api.slack.com/apps → **Create New App** → **From a manifest** → pick your workspace → paste `slack-bot/manifest.yaml` → **Next** → **Create**:
   ```yaml
   display_information:
     name: claude-box
   features:
     app_home:
       messages_tab_enabled: true
       messages_tab_read_only_enabled: false
     bot_user:
       display_name: claude-box
       always_online: true
   oauth_config:
     scopes:
       bot:
         - app_mentions:read
         - chat:write
         - im:history
         - im:read
         - im:write
   settings:
     event_subscriptions:
       bot_events:
         - app_mention
         - message.im
     socket_mode_enabled: true
   ```

2. **Install App** → **Install to Workspace** → **Allow** → copy the **Bot User OAuth Token** (`xoxb-...`).
3. **Basic Information** → **App-Level Tokens** → **Generate Token and Scopes** → name `socket` → add scope `connections:write` → **Generate** → copy the token (`xapp-...`).

4. Slack → your profile picture → **Profile** → **⋮** → **Copy member ID**.
5. Infisical → **Access Bundles** → **Create Access Bundle** → name `claude-box-bot`.

6. Open `claude-box-bot` → **Add Service** → **Create New Service** → **Custom HTTP API**:
   - Name: `slack`
   - Host: `slack.com`
   - Credential: **Pass-through**
   - Substitutions (Replace In: **Headers**):
     - Replace `xoxb-AGENTVAULT-BOT` with the bot token
     - Replace `xapp-AGENTVAULT-APP` with the app-level token
   - **Add Service**
7. `claude-box-bot` → **Options** → **Manage Access** → **Grant Access** next to the `claude-box` identity.

8. On the dev box, get the bot from the repo and install its dependencies:
   ```bash
   git clone https://github.com/Infisical/agent-reference-architectures ~/agent-reference-architectures
   cp -r ~/agent-reference-architectures/cookbooks/claude-code-dev-box/slack-bot ~/slack-bot
   sudo apt-get install -y python3-venv
   cd ~/slack-bot
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```
9. On the dev box, create the bot's settings file (also in the repo as `slack-bot/agent-vault.env.example`). `SLACK_BOT_TOKEN` and `SLACK_APP_TOKEN` are placeholders, not your real tokens. They must match the substitutions from step 6 exactly:
```bash
cat > ~/slack-bot/agent-vault.env <<'EOF'
INFISICAL_UNIVERSAL_AUTH_CLIENT_ID=<client-id>
INFISICAL_UNIVERSAL_AUTH_CLIENT_SECRET=<client-secret>
INFISICAL_AGENT_VAULT_PROJECT_ID=<project-id>
INFISICAL_AGENT_VAULT_PROXY_ADDRESS=<proxy-tailnet-ip>:17323
GH_TOKEN=ghp_agentvaultplaceholder000000000000000
SLACK_BOT_TOKEN=xoxb-AGENTVAULT-BOT
SLACK_APP_TOKEN=xapp-AGENTVAULT-APP
SLACK_ALLOWED_USER=<your-member-id>
EOF
chmod 600 ~/slack-bot/agent-vault.env
```

10. On the dev box, create the service file (also in the repo as `slack-bot/slack-bot.service`):
```bash
sudo tee /etc/systemd/system/slack-bot.service > /dev/null <<'EOF'
[Unit]
Description=Slack bot for Claude Code
After=network-online.target tailscaled.service
Wants=network-online.target

[Service]
User=ubuntu
WorkingDirectory=/home/ubuntu/slack-bot
EnvironmentFile=/home/ubuntu/slack-bot/agent-vault.env
Environment=PYTHONUNBUFFERED=1
ExecStart=/usr/bin/infisical agent-vault run --access-bundle claude-box-bot --no-skills -- /home/ubuntu/slack-bot/.venv/bin/python /home/ubuntu/slack-bot/bot.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
```
11. Start it and watch the logs:
    ```bash
    sudo systemctl daemon-reload
    sudo systemctl enable --now slack-bot
    journalctl -u slack-bot -f
    ```
12. Slack → **Apps** → `claude-box` → **Messages** → send a task. Reply in the thread to follow up.

## How the Slack bot's traffic flows

The bot runs under `infisical agent-vault run --access-bundle claude-box-bot`, so its Slack API calls go through the proxy. The bot sends the placeholder tokens from `SLACK_BOT_TOKEN` and `SLACK_APP_TOKEN` (`xoxb-AGENTVAULT-BOT`, `xapp-AGENTVAULT-APP`), and the proxy swaps them for the real ones. The proxy can't carry WebSockets, so the bot opens Slack's Socket Mode websocket directly. That connection carries no token: its URL comes from `apps.connections.open`, which goes through the proxy, and it can only be used once.

Each task starts Claude with `infisical agent-vault run --access-bundle claude-box`, so Claude gets its own session from the `claude-box` bundle, the same as typing `claude` in a terminal. Replies in a Slack thread continue the same Claude session.
