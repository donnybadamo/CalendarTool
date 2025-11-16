# Calendar Sync Tool

A Python-based calendar synchronization tool that creates blocking events across multiple Google and Microsoft calendars. When an event exists on any calendar, it automatically creates "Busy" blocking events on all other calendars to prevent scheduling conflicts.

## Features

- **Multi-Calendar Support**: Sync across Google Calendar and Microsoft Outlook/365 calendars
- **Bidirectional Sync**: Any calendar can be the source of events
- **Smart Blocking**: Creates "Busy" events without revealing private event details
- **Recurring Events**: Handles recurring events properly
- **Conflict Prevention**: Uses SQLite database to prevent duplicate blocks and sync loops
- **Event Updates**: Automatically updates blocking events when source events change
- **Event Deletions**: Removes blocking events when source events are deleted
- **Error Handling**: Retry logic with exponential backoff for API rate limits
- **Scheduled Sync**: Run as daemon with configurable sync interval
- **Dry Run Mode**: Preview changes before applying them

## Requirements

- Python 3.8+
- Google Calendar API credentials (for Gmail calendars)
- Microsoft Azure AD app credentials (for Outlook calendars)
- Internet connection

## Installation

1. **Clone the repository**:
   ```bash
   git clone <repository-url>
   cd CalendarTool
   ```

2. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

3. **Create directories**:
   ```bash
   mkdir -p credentials tokens logs
   ```

## Configuration

### Step 1: Copy Configuration Template

```bash
cp config.example.yaml config.yaml
```

### Step 2: Set Up Google Calendar API

For each Google Calendar you want to sync:

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a new project (or select an existing one)
3. Enable the **Google Calendar API**:
   - Navigate to "APIs & Services" > "Library"
   - Search for "Google Calendar API"
   - Click "Enable"

4. Create OAuth 2.0 credentials:
   - Go to "APIs & Services" > "Credentials"
   - Click "Create Credentials" > "OAuth client ID"
   - Choose "Desktop application"
   - Download the JSON file

5. Save the credentials file:
   ```bash
   mv ~/Downloads/client_secret_*.json credentials/google_personal.json
   ```

6. Repeat for each Google calendar (save with different names like `google_ailenz.json`)

### Step 3: Set Up Microsoft Graph API

For each Microsoft/Outlook calendar you want to sync:

1. Go to [Azure Portal](https://portal.azure.com/)
2. Navigate to "Azure Active Directory" > "App registrations"
3. Click "New registration":
   - Name: "Calendar Sync Tool"
   - Supported account types: Choose based on your needs
   - Redirect URI: `http://localhost` (Public client/native)

4. Note the following values from the "Overview" page:
   - **Application (client) ID**
   - **Directory (tenant) ID**

5. Set up API permissions:
   - Click "API permissions"
   - Add permissions: Microsoft Graph > Delegated permissions
   - Select: `Calendars.ReadWrite`, `User.Read`
   - Click "Grant admin consent" (if you have admin rights)

6. (Optional) Create a client secret for confidential client flow:
   - Click "Certificates & secrets"
   - New client secret
   - Copy the secret value (you won't be able to see it again)

7. Update `config.yaml` with these values for each Microsoft calendar

### Step 4: Configure config.yaml

Edit `config.yaml` and update:

1. **General settings**:
   - Set your timezone (e.g., "America/New_York")
   - Adjust sync interval if needed (default: 10 minutes)
   - Set block title (default: "Busy")

2. **Google calendars**:
   - Update `calendar_id` (use "primary" for main calendar)
   - Set correct paths to credentials and token files
   - Set `enabled: true` for calendars you want to sync

3. **Microsoft calendars**:
   - Add your `client_id`, `tenant_id` from Azure
   - (Optional) Add `client_secret` if using confidential client
   - Set your `user_email` for each calendar
   - Set correct paths to token files
   - Set `enabled: true` for calendars you want to sync

Example configuration:

```yaml
general:
  timezone: "America/New_York"
  sync_interval: 10
  block_title: "Busy"

google_calendars:
  - name: "Personal Gmail"
    calendar_id: "primary"
    credentials_file: "credentials/google_personal.json"
    token_file: "tokens/google_personal_token.json"
    enabled: true

microsoft_calendars:
  - name: "Velocity Advisors"
    client_id: "abc123-..."
    tenant_id: "def456-..."
    token_file: "tokens/ms_velocity_token.json"
    user_email: "you@velocityadvisors.com"
    enabled: true
```

## Authentication Setup

After configuring `config.yaml`, run the setup script to authenticate each calendar:

```bash
python setup.py
```

This will:
- Guide you through OAuth authentication for each calendar
- Save tokens for future use
- Verify that all calendars are accessible

You can also set up specific calendars:

```bash
# Set up only Google calendars
python setup.py --google

# Set up only Microsoft calendars
python setup.py --microsoft

# Set up specific calendar by name
python setup.py --calendar "Personal Gmail"
```

## Usage

### One-Time Sync

Run a single synchronization cycle:

```bash
python sync.py
```

### Continuous Sync (Daemon Mode)

Run continuous synchronization with scheduled intervals:

```bash
python sync.py --daemon
```

This will sync every 10 minutes (or your configured interval).

### Dry Run

Preview changes without actually creating/updating events:

```bash
python sync.py --dry-run
```

### Custom Interval

Override the sync interval from config:

```bash
python sync.py --daemon --interval 5  # Sync every 5 minutes
```

### Full Command Options

```bash
python sync.py --help
```

Options:
- `--config`: Path to config file (default: config.yaml)
- `--daemon`: Run as daemon with scheduled syncs
- `--dry-run`: Preview changes without making them
- `--full-sync`: Force full sync
- `--interval`: Sync interval in minutes
- `--calendar`: Sync only specific calendar by name

## How It Works

1. **Event Detection**: The tool fetches events from all configured calendars
2. **Database Storage**: Events are stored in SQLite with unique hashes to prevent duplicates
3. **Blocking Events**: For each event, blocking events are created on all OTHER calendars
4. **Deduplication**: Events are identified by hash (start time + end time + source calendar)
5. **Updates**: When source events change, blocking events are updated
6. **Deletions**: When source events are deleted, blocking events are removed
7. **Sync Loop Prevention**: Blocking events are tagged with `[AUTO-BLOCK]` and are ignored during sync

## Database

The tool uses SQLite to track:
- All source events and their metadata
- Relationships between source events and blocking events
- Last sync status for each calendar
- Event hashes for deduplication

Database file: `calendar_sync.db` (configurable in config.yaml)

## Logs

Logs are written to:
- Console (stdout)
- Log file: `logs/sync.log` (configurable in config.yaml)

Log levels: DEBUG, INFO, WARNING, ERROR, CRITICAL

## Troubleshooting

### Authentication Issues

**Google Calendar**:
- Make sure OAuth credentials file exists and is valid
- Delete token file and re-run `python setup.py` to re-authenticate
- Check that Google Calendar API is enabled in your project

**Microsoft Calendar**:
- Verify client_id and tenant_id are correct
- Ensure API permissions are granted
- Check that redirect URI is set to `http://localhost`
- For work/school accounts, you may need admin consent

### Sync Issues

**Events not syncing**:
- Check that calendars are enabled in config.yaml
- Verify date range settings (sync_days_past, sync_days_future)
- Run with `--dry-run` to see what would be synced
- Check logs for errors

**Duplicate events**:
- Delete database file and re-sync: `rm calendar_sync.db && python sync.py`
- Check for sync loops in logs

**Rate limiting**:
- Tool has built-in retry logic with exponential backoff
- If persistent, increase sync interval
- Check API quotas in Google Cloud Console / Azure Portal

### Common Errors

**"Configuration file not found"**:
- Copy `config.example.yaml` to `config.yaml`

**"Credentials file not found"**:
- Download OAuth credentials from Google Cloud Console
- Save to path specified in config.yaml

**"Authentication required"**:
- Run `python setup.py` to authenticate

## Advanced Configuration

### Preserve Event Titles

To copy original event titles instead of "Busy":

```yaml
general:
  preserve_titles: true
```

### Sync Recurring Events

To disable syncing of recurring events:

```yaml
sync:
  sync_recurring: false
```

### Custom Block Tag

Change the tag added to blocking events:

```yaml
sync:
  block_tag: "[SYNCED]"
```

### Timezone Handling

All events are handled in your configured timezone:

```yaml
general:
  timezone: "America/New_York"
```

## Running as a Service

### Linux (systemd)

Create `/etc/systemd/system/calendar-sync.service`:

```ini
[Unit]
Description=Calendar Sync Tool
After=network.target

[Service]
Type=simple
User=youruser
WorkingDirectory=/path/to/CalendarTool
ExecStart=/usr/bin/python3 /path/to/CalendarTool/sync.py --daemon
Restart=always

[Install]
WantedBy=multi-user.target
```

Enable and start:
```bash
sudo systemctl enable calendar-sync
sudo systemctl start calendar-sync
sudo systemctl status calendar-sync
```

### macOS (launchd)

Create `~/Library/LaunchAgents/com.calendar.sync.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.calendar.sync</string>
    <key>ProgramArguments</key>
    <array>
        <string>/usr/local/bin/python3</string>
        <string>/path/to/CalendarTool/sync.py</string>
        <string>--daemon</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>WorkingDirectory</key>
    <string>/path/to/CalendarTool</string>
</dict>
</plist>
```

Load:
```bash
launchctl load ~/Library/LaunchAgents/com.calendar.sync.plist
```

### Windows (Task Scheduler)

1. Open Task Scheduler
2. Create Basic Task
3. Trigger: At startup
4. Action: Start a program
   - Program: `python`
   - Arguments: `C:\path\to\CalendarTool\sync.py --daemon`
   - Start in: `C:\path\to\CalendarTool`

## Security Considerations

- **Credentials**: Keep credentials files secure, never commit to version control
- **Tokens**: Token files contain access tokens, protect them appropriately
- **Database**: Database contains event metadata, protect if sensitive
- **Privacy**: Set `preserve_titles: false` to avoid copying private event details

## Project Structure

```
CalendarTool/
├── sync.py                 # Main sync script
├── setup.py               # OAuth setup script
├── config.yaml            # Your configuration (not in git)
├── config.example.yaml    # Configuration template
├── requirements.txt       # Python dependencies
├── README.md             # This file
├── modules/
│   ├── __init__.py
│   ├── config.py         # Configuration management
│   ├── database.py       # SQLite database operations
│   ├── google_calendar.py    # Google Calendar API wrapper
│   ├── microsoft_calendar.py # Microsoft Graph API wrapper
│   └── sync_engine.py    # Core sync logic
├── credentials/          # OAuth credentials (not in git)
├── tokens/              # OAuth tokens (not in git)
└── logs/                # Log files
```

## License

This project is provided as-is for personal use.

## Support

For issues or questions:
1. Check the logs in `logs/sync.log`
2. Run with `--dry-run` to preview behavior
3. Review configuration in `config.yaml`
4. Check API credentials and permissions

## Contributing

Contributions are welcome! Please:
1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Submit a pull request

## Changelog

### Version 1.0.0
- Initial release
- Support for Google Calendar and Microsoft Graph APIs
- Bidirectional sync with blocking events
- SQLite-based sync state tracking
- Error handling and retry logic
- Daemon mode for continuous sync
