#!/usr/bin/env python3
"""
Setup script for calendar sync tool.
Handles OAuth authentication for Google and Microsoft calendars.
"""

import os
import sys
import argparse
import logging
from typing import Dict, Any

# Add modules to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from modules.config import Config, ConfigurationError
from modules.google_calendar import GoogleCalendarAPI
from modules.microsoft_calendar import MicrosoftCalendarAPI

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def setup_google_calendar(cal_config: Dict[str, Any], timezone: str):
    """Set up OAuth for a Google Calendar.

    Args:
        cal_config: Calendar configuration
        timezone: User's timezone
    """
    logger.info(f"Setting up Google Calendar: {cal_config['name']}")

    # Check if credentials file exists
    if not os.path.exists(cal_config['credentials_file']):
        logger.error(f"Credentials file not found: {cal_config['credentials_file']}")
        logger.error("Please download OAuth credentials from Google Cloud Console:")
        logger.error("  1. Go to https://console.cloud.google.com/")
        logger.error("  2. Create a project (or select existing)")
        logger.error("  3. Enable Google Calendar API")
        logger.error("  4. Create OAuth 2.0 credentials (Desktop application)")
        logger.error("  5. Download JSON and save to: " + cal_config['credentials_file'])
        return False

    try:
        # Create directories
        os.makedirs(os.path.dirname(cal_config['token_file']), exist_ok=True)

        # Initialize API (this will trigger OAuth flow if needed)
        calendar = GoogleCalendarAPI(cal_config, timezone)

        logger.info(f"✓ Successfully authenticated {cal_config['name']}")
        logger.info(f"  Token saved to: {cal_config['token_file']}")
        return True

    except Exception as e:
        logger.error(f"Failed to set up {cal_config['name']}: {e}")
        return False


def setup_microsoft_calendar(cal_config: Dict[str, Any], timezone: str):
    """Set up OAuth for a Microsoft Calendar.

    Args:
        cal_config: Calendar configuration
        timezone: User's timezone
    """
    logger.info(f"Setting up Microsoft Calendar: {cal_config['name']}")

    # Validate configuration
    if cal_config['client_id'] == 'YOUR_AZURE_APP_CLIENT_ID':
        logger.error(f"Please configure Azure app credentials in config.yaml for {cal_config['name']}")
        logger.error("Steps to get credentials:")
        logger.error("  1. Go to https://portal.azure.com/")
        logger.error("  2. Navigate to Azure Active Directory > App registrations")
        logger.error("  3. Create a new registration (or use existing)")
        logger.error("  4. Note the Application (client) ID and Directory (tenant) ID")
        logger.error("  5. Add redirect URI: http://localhost")
        logger.error("  6. Grant API permissions: Calendars.ReadWrite, User.Read")
        logger.error("  7. (Optional) Create a client secret for confidential client flow")
        logger.error("  8. Update config.yaml with client_id, tenant_id, and optionally client_secret")
        return False

    try:
        # Create directories
        os.makedirs(os.path.dirname(cal_config['token_file']), exist_ok=True)

        # Initialize API (this will trigger OAuth flow if needed)
        import msal

        authority = f"https://login.microsoftonline.com/{cal_config.get('tenant_id', 'common')}"
        scopes = ['Calendars.ReadWrite', 'User.Read']

        if cal_config.get('client_secret'):
            # Confidential client flow
            app = msal.ConfidentialClientApplication(
                cal_config['client_id'],
                authority=authority,
                client_credential=cal_config['client_secret']
            )
            logger.info("Using confidential client flow...")
        else:
            # Public client flow
            app = msal.PublicClientApplication(
                cal_config['client_id'],
                authority=authority
            )
            logger.info("Using public client flow...")

        # Try device code flow
        flow = app.initiate_device_flow(scopes=scopes)
        if 'user_code' not in flow:
            raise Exception("Failed to create device flow")

        print("\n" + "=" * 60)
        print(flow['message'])
        print("=" * 60 + "\n")

        # Wait for user to authenticate
        result = app.acquire_token_by_device_flow(flow)

        if 'access_token' in result:
            # Save token
            with open(cal_config['token_file'], 'w') as f:
                f.write(app.token_cache.serialize())

            logger.info(f"✓ Successfully authenticated {cal_config['name']}")
            logger.info(f"  Token saved to: {cal_config['token_file']}")
            return True
        else:
            logger.error(f"Authentication failed: {result.get('error_description', 'Unknown error')}")
            return False

    except Exception as e:
        logger.error(f"Failed to set up {cal_config['name']}: {e}")
        return False


def main():
    """Main setup function."""
    parser = argparse.ArgumentParser(
        description='Set up OAuth authentication for calendar sync tool'
    )
    parser.add_argument(
        '--config',
        default='config.yaml',
        help='Path to configuration file (default: config.yaml)'
    )
    parser.add_argument(
        '--calendar',
        help='Set up specific calendar by name (default: all calendars)'
    )
    parser.add_argument(
        '--google',
        action='store_true',
        help='Set up only Google calendars'
    )
    parser.add_argument(
        '--microsoft',
        action='store_true',
        help='Set up only Microsoft calendars'
    )

    args = parser.parse_args()

    # Load configuration
    try:
        config = Config(args.config)
    except ConfigurationError as e:
        logger.error(f"Configuration error: {e}")
        return 1

    logger.info("=" * 60)
    logger.info("Calendar Sync Tool - OAuth Setup")
    logger.info("=" * 60)

    success_count = 0
    failure_count = 0

    # Set up Google calendars
    if not args.microsoft:
        google_calendars = config.get_google_calendars()
        if args.calendar:
            google_calendars = [c for c in google_calendars if c['name'] == args.calendar]

        for cal_config in google_calendars:
            print()
            if setup_google_calendar(cal_config, config.timezone):
                success_count += 1
            else:
                failure_count += 1

    # Set up Microsoft calendars
    if not args.google:
        microsoft_calendars = config.get_microsoft_calendars()
        if args.calendar:
            microsoft_calendars = [c for c in microsoft_calendars if c['name'] == args.calendar]

        for cal_config in microsoft_calendars:
            print()
            if setup_microsoft_calendar(cal_config, config.timezone):
                success_count += 1
            else:
                failure_count += 1

    # Summary
    print()
    logger.info("=" * 60)
    logger.info("Setup Complete")
    logger.info(f"  Successful: {success_count}")
    logger.info(f"  Failed: {failure_count}")
    logger.info("=" * 60)

    if failure_count == 0:
        logger.info("All calendars configured successfully!")
        logger.info("You can now run: python sync.py")
        return 0
    else:
        logger.warning("Some calendars failed to set up. Please check errors above.")
        return 1


if __name__ == '__main__':
    sys.exit(main())
