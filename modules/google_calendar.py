"""
Google Calendar API wrapper.
Handles authentication and operations for Google Calendar.
"""

import os
import json
from datetime import datetime, timedelta
from typing import List, Dict, Optional, Any
import logging
import time

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
import pytz

logger = logging.getLogger(__name__)

# Google Calendar API scopes
SCOPES = ['https://www.googleapis.com/auth/calendar']


class GoogleCalendarAPI:
    """Wrapper for Google Calendar API operations."""

    def __init__(self, calendar_config: Dict[str, Any], timezone: str):
        """Initialize Google Calendar API client.

        Args:
            calendar_config: Calendar configuration dictionary
            timezone: User's timezone
        """
        self.name = calendar_config['name']
        self.calendar_id = calendar_config['calendar_id']
        self.credentials_file = calendar_config['credentials_file']
        self.token_file = calendar_config['token_file']
        self.timezone = pytz.timezone(timezone)
        self.service = None
        self._authenticate()

    def _authenticate(self):
        """Authenticate with Google Calendar API."""
        creds = None

        # Load existing token if available
        if os.path.exists(self.token_file):
            try:
                creds = Credentials.from_authorized_user_file(self.token_file, SCOPES)
                logger.debug(f"Loaded credentials from {self.token_file}")
            except Exception as e:
                logger.warning(f"Error loading credentials: {e}")

        # Refresh or get new credentials
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                try:
                    creds.refresh(Request())
                    logger.info(f"Refreshed Google credentials for {self.name}")
                except Exception as e:
                    logger.error(f"Error refreshing credentials: {e}")
                    creds = None

            if not creds:
                if not os.path.exists(self.credentials_file):
                    raise FileNotFoundError(
                        f"Credentials file not found: {self.credentials_file}\n"
                        f"Run setup.py to configure OAuth for {self.name}"
                    )

                flow = InstalledAppFlow.from_client_secrets_file(
                    self.credentials_file, SCOPES)
                creds = flow.run_local_server(port=0)
                logger.info(f"Obtained new Google credentials for {self.name}")

            # Save credentials
            os.makedirs(os.path.dirname(self.token_file), exist_ok=True)
            with open(self.token_file, 'w') as token:
                token.write(creds.to_json())
            logger.info(f"Saved credentials to {self.token_file}")

        # Build service
        self.service = build('calendar', 'v3', credentials=creds)
        logger.info(f"Google Calendar API initialized for {self.name}")

    def _retry_on_error(self, func, *args, max_retries=5, **kwargs):
        """Retry function on rate limit or temporary errors.

        Args:
            func: Function to call
            max_retries: Maximum number of retries

        Returns:
            Function result
        """
        delay = 1
        for attempt in range(max_retries):
            try:
                return func(*args, **kwargs)
            except HttpError as e:
                if e.resp.status in [429, 503]:  # Rate limit or service unavailable
                    if attempt < max_retries - 1:
                        logger.warning(f"API error {e.resp.status}, retrying in {delay}s...")
                        time.sleep(delay)
                        delay = min(delay * 2, 60)
                        continue
                raise
            except Exception as e:
                logger.error(f"Error in API call: {e}")
                raise

    def get_events(self, time_min: datetime, time_max: datetime) -> List[Dict[str, Any]]:
        """Get events from calendar within time range.

        Args:
            time_min: Start of time range
            time_max: End of time range

        Returns:
            List of normalized event dictionaries
        """
        try:
            # Convert to RFC3339 format
            time_min_str = time_min.isoformat()
            time_max_str = time_max.isoformat()

            def _fetch_events():
                return self.service.events().list(
                    calendarId=self.calendar_id,
                    timeMin=time_min_str,
                    timeMax=time_max_str,
                    singleEvents=True,  # Expand recurring events
                    orderBy='startTime'
                ).execute()

            result = self._retry_on_error(_fetch_events)
            events = result.get('items', [])

            # Normalize events
            normalized_events = []
            for event in events:
                normalized = self._normalize_event(event)
                if normalized:
                    normalized_events.append(normalized)

            logger.info(f"Retrieved {len(normalized_events)} events from {self.name}")
            return normalized_events

        except Exception as e:
            logger.error(f"Error getting events from {self.name}: {e}")
            raise

    def _normalize_event(self, event: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Normalize Google Calendar event to standard format.

        Args:
            event: Google Calendar event

        Returns:
            Normalized event dictionary or None if should be skipped
        """
        # Skip if this is a blocking event we created
        description = event.get('description', '')
        if description.startswith('[AUTO-BLOCK]'):
            return None

        event_id = event['id']
        start = event.get('start', {})
        end = event.get('end', {})

        # Determine if all-day event
        is_all_day = 'date' in start

        if is_all_day:
            start_time = datetime.fromisoformat(start['date'])
            end_time = datetime.fromisoformat(end['date'])
        else:
            start_time = datetime.fromisoformat(start['dateTime'].replace('Z', '+00:00'))
            end_time = datetime.fromisoformat(end['dateTime'].replace('Z', '+00:00'))

        # Check if recurring
        is_recurring = 'recurringEventId' in event

        return {
            'event_id': event_id,
            'title': event.get('summary', 'Untitled'),
            'start_time': start_time.isoformat(),
            'end_time': end_time.isoformat(),
            'is_all_day': is_all_day,
            'is_recurring': is_recurring,
            'calendar_name': self.name,
            'calendar_type': 'google',
            'raw_event': event
        }

    def create_blocking_event(self, source_event: Dict[str, Any],
                            block_title: str, block_tag: str) -> str:
        """Create a blocking event on this calendar.

        Args:
            source_event: Source event data
            block_title: Title for blocking event
            block_tag: Tag to add to description

        Returns:
            Created event ID
        """
        start_time = datetime.fromisoformat(source_event['start_time'])
        end_time = datetime.fromisoformat(source_event['end_time'])
        is_all_day = source_event['is_all_day']

        # Build event body
        event_body = {
            'summary': block_title,
            'description': f"{block_tag} Blocking event synced from {source_event['calendar_name']}",
            'transparency': 'opaque',  # Shows as busy
        }

        if is_all_day:
            event_body['start'] = {'date': start_time.date().isoformat()}
            event_body['end'] = {'date': end_time.date().isoformat()}
        else:
            event_body['start'] = {
                'dateTime': start_time.isoformat(),
                'timeZone': str(self.timezone)
            }
            event_body['end'] = {
                'dateTime': end_time.isoformat(),
                'timeZone': str(self.timezone)
            }

        try:
            def _create():
                return self.service.events().insert(
                    calendarId=self.calendar_id,
                    body=event_body
                ).execute()

            created_event = self._retry_on_error(_create)
            logger.info(f"Created blocking event on {self.name}: {created_event['id']}")
            return created_event['id']

        except Exception as e:
            logger.error(f"Error creating blocking event on {self.name}: {e}")
            raise

    def update_blocking_event(self, event_id: str, source_event: Dict[str, Any],
                            block_title: str, block_tag: str) -> str:
        """Update an existing blocking event.

        Args:
            event_id: Event ID to update
            source_event: Updated source event data
            block_title: Title for blocking event
            block_tag: Tag to add to description

        Returns:
            Updated event ID
        """
        start_time = datetime.fromisoformat(source_event['start_time'])
        end_time = datetime.fromisoformat(source_event['end_time'])
        is_all_day = source_event['is_all_day']

        # Build event body
        event_body = {
            'summary': block_title,
            'description': f"{block_tag} Blocking event synced from {source_event['calendar_name']}",
            'transparency': 'opaque',
        }

        if is_all_day:
            event_body['start'] = {'date': start_time.date().isoformat()}
            event_body['end'] = {'date': end_time.date().isoformat()}
        else:
            event_body['start'] = {
                'dateTime': start_time.isoformat(),
                'timeZone': str(self.timezone)
            }
            event_body['end'] = {
                'dateTime': end_time.isoformat(),
                'timeZone': str(self.timezone)
            }

        try:
            def _update():
                return self.service.events().update(
                    calendarId=self.calendar_id,
                    eventId=event_id,
                    body=event_body
                ).execute()

            updated_event = self._retry_on_error(_update)
            logger.info(f"Updated blocking event on {self.name}: {event_id}")
            return updated_event['id']

        except Exception as e:
            logger.error(f"Error updating blocking event on {self.name}: {e}")
            raise

    def delete_event(self, event_id: str):
        """Delete an event from calendar.

        Args:
            event_id: Event ID to delete
        """
        try:
            def _delete():
                return self.service.events().delete(
                    calendarId=self.calendar_id,
                    eventId=event_id
                ).execute()

            self._retry_on_error(_delete)
            logger.info(f"Deleted event from {self.name}: {event_id}")

        except HttpError as e:
            if e.resp.status == 404:
                logger.warning(f"Event {event_id} not found on {self.name}, may already be deleted")
            else:
                raise
        except Exception as e:
            logger.error(f"Error deleting event from {self.name}: {e}")
            raise
