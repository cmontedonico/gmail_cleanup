# Gmail Cleanup & Digest

Automated Gmail cleanup and daily digest tool. Integrates with [Claude Code](https://claude.ai/claude-code) via MCP for interactive email management.

**Features:**
- Rule-based email cleanup (trash, archive, mark as read, label)
- Daily HTML digest sent to your inbox with email summary by category
- Interactive Gmail access from Claude Code via MCP server
- Scheduled nightly execution via macOS launchd
- Dry-run mode for safe previewing before executing

## Architecture

```
gmail-tools/
├── auth.py              # Shared OAuth module (reuses MCP server tokens)
├── cleanup.py           # Cleanup engine with configurable rules
├── digest.py            # HTML digest generator and sender
├── config.yaml.example  # Configuration template
├── requirements.txt     # Python dependencies
├── run_nightly.sh       # Wrapper script for scheduled execution
└── templates/
    └── digest.html      # Jinja2 email template (responsive)
```

## Prerequisites

- Python 3.10+
- Node.js 22+ (for MCP server)
- macOS (for launchd scheduling; Linux users can use cron)
- A Google account with Gmail

---

## Setup

### 1. Google Cloud Project

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a new project (or select an existing one)
3. Enable the **Gmail API**:
   - Navigate to **APIs & Services** > **Library**
   - Search for "Gmail API" and click **Enable**
4. Configure the **OAuth consent screen**:
   - Go to **APIs & Services** > **OAuth consent screen**
   - Select **External** user type
   - Fill in the required fields (app name, support email)
   - Add scopes: `gmail.modify`, `gmail.send`, `gmail.labels`
   - Under **Test users**, add your Gmail address
5. Create **OAuth 2.0 credentials**:
   - Go to **APIs & Services** > **Credentials**
   - Click **Create Credentials** > **OAuth client ID**
   - Application type: **Desktop app**
   - Download the JSON file
6. Place the downloaded file at:
   ```bash
   mkdir -p ~/.gmail-mcp
   mv ~/Downloads/client_secret_*.json ~/.gmail-mcp/gcp-oauth.keys.json
   ```

> **Security note:** Never share or commit your `gcp-oauth.keys.json` or `credentials.json` files. They contain sensitive OAuth credentials specific to your Google Cloud project.

### 2. Authenticate

Install the MCP server and run the OAuth flow:

```bash
npx @shinzolabs/gmail-mcp auth
```

This opens your browser for Google OAuth consent. After authorizing, tokens are saved to `~/.gmail-mcp/credentials.json`.

> **Node.js compatibility:** If you encounter `ERR_PACKAGE_PATH_NOT_EXPORTED` errors, ensure you have `zod@3.25+` installed:
> ```bash
> cd ~/.gmail-mcp && npm init -y && npm install @shinzolabs/gmail-mcp zod@3.25
> npx gmail-mcp auth
> ```

### 3. Install Python Dependencies

```bash
cd gmail-tools
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 4. Configure

```bash
cp config.yaml.example config.yaml
```

Edit `config.yaml` with your email and cleanup rules (see [Configuration](#configuration) below).

### 5. Claude Code MCP Integration (Optional)

Add the Gmail MCP server to Claude Code for interactive email access:

```bash
claude mcp add --scope user gmail -- npx @shinzolabs/gmail-mcp
```

This enables 50+ Gmail operations directly from Claude Code: search emails, manage labels, create drafts, manage filters, and more.

---

## Usage

### Cleanup

Preview what would be cleaned (no changes made):
```bash
.venv/bin/python cleanup.py --dry-run
```

Execute cleanup:
```bash
.venv/bin/python cleanup.py
```

Mark ALL unread emails as read (one-time operation):
```bash
.venv/bin/python cleanup.py --clean-unread
```

### Digest

Preview digest without sending:
```bash
.venv/bin/python digest.py --no-send --output /tmp/digest.html
open /tmp/digest.html
```

Generate and send digest:
```bash
.venv/bin/python digest.py
```

### Scheduled Execution (macOS)

The included `run_nightly.sh` runs cleanup followed by digest. To schedule it with launchd:

1. Create the plist file at `~/Library/LaunchAgents/com.claude.gmail-tools.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.claude.gmail-tools</string>
    <key>ProgramArguments</key>
    <array>
        <string>/bin/bash</string>
        <string>/path/to/gmail-tools/run_nightly.sh</string>
    </array>
    <key>StartCalendarInterval</key>
    <dict>
        <key>Hour</key>
        <integer>23</integer>
        <key>Minute</key>
        <integer>0</integer>
    </dict>
    <key>StandardOutPath</key>
    <string>/path/to/gmail-tools/logs/launchd_stdout.log</string>
    <key>StandardErrorPath</key>
    <string>/path/to/gmail-tools/logs/launchd_stderr.log</string>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PATH</key>
        <string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
    </dict>
</dict>
</plist>
```

2. Update the paths in the plist to match your installation directory.

3. Load the agent:
```bash
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.claude.gmail-tools.plist
```

4. Verify it's active:
```bash
launchctl list | grep gmail
```

> If your Mac is asleep at the scheduled time, the job will run when it wakes up.

For **Linux** users, use cron instead:
```bash
crontab -e
# Add: 0 23 * * * /path/to/gmail-tools/run_nightly.sh
```

---

## Configuration

The `config.yaml` file controls all behavior. Copy from `config.yaml.example` and customize.

### Cleanup Rules

All cleanup rules only process **unread** emails.

#### Newsletters

Match emails by sender domain or keyword. Each rule needs a `sender` and an `action`:

```yaml
cleanup:
  newsletters:
    - sender: "opentable.com"
      action: trash
    - sender: "noreply@medium.com"
      action: archive
    - sender: "godaddy"
      action: mark_read
```

#### Promotions

Automatically archive Gmail's promotional category emails older than N days:

```yaml
  promotions:
    enabled: true
    older_than_days: 3
```

#### Custom Rules

Advanced rules with optional subject regex and age filters:

```yaml
  custom_rules:
    - name: "Old LinkedIn notifications"
      sender: "notifications-noreply@linkedin.com"
      older_than_days: 2
      action: archive

    - name: "Dependabot alerts"
      sender: "notifications@github.com"
      subject_regex: "\\[.*\\] (Re: )?(Dependabot|CodeQL)"
      older_than_days: 1
      action: archive

    - name: "Weekly reports"
      sender: "reports@company.com"
      subject_regex: "Weekly.*Report"
      older_than_days: 7
      action: label
      label: "old-reports"
```

### Available Actions

| Action | Description |
|---|---|
| `trash` | Move to trash (auto-deleted after 30 days) |
| `archive` | Remove from inbox, keep in All Mail |
| `mark_read` | Mark as read, keep in inbox |
| `label` | Add a Gmail label (requires `label` field) |

### Digest Categories

Configure which email categories appear in the daily digest:

```yaml
digest:
  lookback_hours: 24
  max_per_category: 10
  categories:
    - name: "Important"
      query: "is:important is:unread"
      icon: "!"
    - name: "Updates"
      query: "is:unread category:updates"
      icon: "#"
```

Categories use [Gmail search syntax](https://support.google.com/mail/answer/7190). You can add, remove, or reorder them.

---

## Keeping Rules Updated

As you identify new unwanted senders, simply add them to `config.yaml` under `newsletters`:

```yaml
    - sender: "newspammer.com"
      action: trash
```

Then run `cleanup.py --dry-run` to verify before executing.

**Tips:**
- Use partial domain matches: `sender: "opentable"` matches any email from addresses containing "opentable"
- Use `--dry-run` to preview before any cleanup
- Check `logs/` for execution history and JSON reports
- Custom rules support regex for subject matching and age-based filtering
- The digest includes a summary of the cleanup report when both run together

---

## Security

- **Credentials are never stored in this repository.** All OAuth tokens and keys live in `~/.gmail-mcp/` and are excluded via `.gitignore`.
- `config.yaml` is also excluded from git since it contains your personal email and rules. Only `config.yaml.example` is tracked.
- The OAuth token has `gmail.modify`, `gmail.send`, and `gmail.labels` scopes — enough for cleanup and digest, but not full account access.
- Tokens auto-refresh when expired. If refresh fails, re-run `npx @shinzolabs/gmail-mcp auth`.

---

## License

MIT License - see [LICENSE](LICENSE) for details.

**Author:** [Cesar Montedonico](https://github.com/cmontedonico)
