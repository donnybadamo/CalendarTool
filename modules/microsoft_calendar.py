"""
Microsoft Graph API wrapper.
Handles authentication and operations for Outlook/Microsoft 365 calendars.
"""

import os
import json
from datetime import datetime, timedelta
from typing import List, Dict, Optional, Any
import logging
import time

import msal
import requests
import pytz

logger = logging.getLogger(__name__)

# Microsoft Graph API endpoints
GRAPH_API_ENDPOINT = 'https://graph.microsoft.com/v1.0'
AUTHORITY = 'https://login.microsoftonline.com/'

# Required scopes
SCOPES = ['Calendars.ReadWrite', 'User.Read']


class MicrosoftCalendarAPI:
    """Wrapper for Microsoft Graph API calendar operations."""

    def __init__(self, calendar_config: Dict[str, Any], timezone: str):
        """Initialize Microsoft Calendar API client.

        Args:
            calendar_config: Calendar configuration dictionary
            timezone: User's timezone
        """
        self.name = calendar_config['name']
        self.client_id = calendar_config['client_id']
        self.tenant_id = calendar_config.get('tenant_id', 'common')
        self.client_secret = calendar_config.get('client_secret')
        self.user_email = calendar_config.get('user_email')
        self.token_file = calendar_config['token_file']
        self.timezone = pytz.timezone(timezone)
        self.access_token = None
        self.app = None
        self._authenticate()

    def _authenticate(self):
        """Authenticate with Microsoft Graph API."""
        # Create MSAL application
        authority_url = f"{AUTHORITY}{self.tenant_id}"

        if self.client_secret:
            # Confidential client flow
            self.app = msal.ConfidentialClientApplication(
                self.client_id,
                authority=authority_url,
                client_credential=self.client_secret
            )
        else:
            # Public client flow
            self.app = msal.PublicClientApplication(
                self.client_id,
                authority=authority_url
            )

        # Try to load cached token
        token_cache = self._load_token_cache()
        if token_cache:
            self.app.token_cache.deserialize(token_cache)

        # Try to get token silently
        accounts = self.app.get_accounts()
        if accounts:
            result = self.app.acquire_token_silent(SCOPES, account=accounts[0])
            if result and 'access_token' in result:
                self.access_token = result['access_token']
                logger.info(f"Using cached token for {self.name}")
                self._save_token_cache()
                return

        # Need to authenticate interactively
        logger.info(f"No valid token found for {self.name}, interactive auth required")
        logger.info("Run setup.py to authenticate this calendar")

        # Try device flow as fallback for headless systems
        if not self.client_secret:
            try:
                flow = self.app.initiate_device_flow(scopes=SCOPES)
                if 'user_code' not in flow:
                    raise Exception("Failed to create device flow")

                print(flow['message'])
                result = self.app.acquire_token_by_device_flow(flow)

                if 'access_token' in result:
                    self.access_token = result['access_token']
                    self._save_token_cache()
                    logger.info(f"Successfully authenticated {self.name}")
                    return
            except Exception as e:
                logger.error(f"Device flow authentication failed: {e}")

        raise Exception(f"Authentication required for {self.name}. Run setup.py first.")

    def _load_token_cache(self) -> Optional[str]:
        """Load token cache from file.

        Returns:
            Token cache string or None
        """
        if os.path.exists(self.token_file):
            try:
                with open(self.token_file, 'r') as f:
                    return f.read()
            except Exception as e:
                logger.warning(f"Error loading token cache: {e}")
        return None

    def _save_token_cache(self):
        """Save token cache to file."""
        if self.app.token_cache.has_state_changed:
            try:
                os.makedirs(os.path.dirname(self.token_file), exist_ok=True)
                with open(self.token_file, 'w') as f:
                    f.write(self.app.token_cache.serialize())
                logger.debug(f"Saved token cache to {self.token_file}")
            except Exception as e:
                logger.error(f"Error saving token cache: {e}")

    def _get_headers(self) -> Dict[str, str]:
        """Get HTTP headers with authorization token.

        Returns:
            Headers dictionary
        """
        return {
            'Authorization': f'Bearer {self.access_token}',
            'Content-Type': 'application/json'
        }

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
                response = func(*args, **kwargs)

                # Check for rate limiting
                if response.status_code == 429:
                    retry_after = int(response.headers.get('Retry-After', delay))
                    if attempt < max_retries - 1:
                        logger.warning(f"Rate limited, retrying in {retry_after}s...")
                        time.sleep(retry_after)
                        continue

                # Check for other errors
                if response.status_code >= 400:
                    logger.error(f"API error {response.status_code}: {response.text}")
                    response.raise_for_status()

                return response

            except requests.exceptions.RequestException as e:
                if attempt < max_retries - 1:
                    logger.warning(f"Request error, retrying in {delay}s: {e}")
                    time.sleep(delay)
                    delay = min(delay * 2, 60)
                    continue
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
            # Format times for Graph API
            time_min_str = time_min.strftime('%Y-%m-%dT%H:%M:%S')
            time_max_str = time_max.strftime('%Y-%m-%dT%H:%M:%S')

            # Build API URL
            url = f"{GRAPH_API_ENDPOINT}/me/calendarView"
            params = {
                'startDateTime': time_min_str,
                'endDateTime': time_max_str,
                '$orderby': 'start/dateTime',
                '$top': 1000  # Maximum results per page
            }

            events = []
            while url:
                response = self._retry_on_error(
                    requests.get,
                    url,
                    headers=self._get_headers(),
                    params=params if not events else None  # Only first request needs params
                )

                data = response.json()
                page_events = data.get('value', [])
                events.extend(page_events)

                # Check for pagination
                url = data.get('@odata.nextLink')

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
        """Normalize Microsoft Graph event to standard format.

        Args:
            event: Microsoft Graph event

        Returns:
            Normalized event dictionary or None if should be skipped
        """
        # Skip if this is a blocking event we created
        body = event.get('body', {}).get('content', '')
        if body.startswith('[AUTO-BLOCK]'):
            return None

        event_id = event['id']
        start = event.get('start', {})
        end = event.get('end', {})

        # Determine if all-day event
        is_all_day = event.get('isAllDay', False)

        # Parse times
        start_str = start.get('dateTime')
        end_str = end.get('dateTime')

        if is_all_day:
            start_time = datetime.fromisoformat(start_str)
            end_time = datetime.fromisoformat(end_str)
        else:
            # Microsoft Graph returns times in the event's timezone
            start_time = datetime.fromisoformat(start_str)
            end_time = datetime.fromisoformat(end_str)

        # Check if recurring
        is_recurring = event.get('recurrence') is not None or event.get('seriesMasterId') is not None

        return {
            'event_id': event_id,
            'title': event.get('subject', 'Untitled'),
            'start_time': start_time.isoformat(),
            'end_time': end_time.isoformat(),
            'is_all_day': is_all_day,
            'is_recurring': is_recurring,
            'calendar_name': self.name,
            'calendar_type': 'microsoft',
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
            'subject': block_title,
            'body': {
                'contentType': 'Text',
                'content': f"{block_tag} Blocking event synced from {source_event['calendar_name']}"
            },
            'showAs': 'busy',
            'isAllDay': is_all_day
        }

        if is_all_day:
            event_body['start'] = {
                'dateTime': start_time.date().isoformat() + 'T00:00:00',
                'timeZone': str(self.timezone)
            }
            event_body['end'] = {
                'dateTime': end_time.date().isoformat() + 'T00:00:00',
                'timeZone': str(self.timezone)
            }
        else:
            event_body['start'] = {
                'dateTime': start_time.strftime('%Y-%m-%dT%H:%M:%S'),
                'timeZone': str(self.timezone)
            }
            event_body['end'] = {
                'dateTime': end_time.strftime('%Y-%m-%dT%H:%M:%S'),
                'timeZone': str(self.timezone)
            }

        try:
            url = f"{GRAPH_API_ENDPOINT}/me/events"
            response = self._retry_on_error(
                requests.post,
                url,
                headers=self._get_headers(),
                json=event_body
            )

            created_event = response.json()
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
            'subject': block_title,
            'body': {
                'contentType': 'Text',
                'content': f"{block_tag} Blocking event synced from {source_event['calendar_name']}"
            },
            'showAs': 'busy',
            'isAllDay': is_all_day
        }

        if is_all_day:
            event_body['start'] = {
                'dateTime': start_time.date().isoformat() + 'T00:00:00',
                'timeZone': str(self.timezone)
            }
            event_body['end'] = {
                'dateTime': end_time.date().isoformat() + 'T00:00:00',
                'timeZone': str(self.timezone)
            }
        else:
            event_body['start'] = {
                'dateTime': start_time.strftime('%Y-%m-%dT%H:%M:%S'),
                'timeZone': str(self.timezone)
            }
            event_body['end'] = {
                'dateTime': end_time.strftime('%Y-%m-%dT%H:%M:%S'),
                'timeZone': str(self.timezone)
            }

        try:
            url = f"{GRAPH_API_ENDPOINT}/me/events/{event_id}"
            response = self._retry_on_error(
                requests.patch,
                url,
                headers=self._get_headers(),
                json=event_body
            )

            updated_event = response.json()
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
            url = f"{GRAPH_API_ENDPOINT}/me/events/{event_id}"
            response = self._retry_on_error(
                requests.delete,
                url,
                headers=self._get_headers()
            )

            if response.status_code == 204:
                logger.info(f"Deleted event from {self.name}: {event_id}")
            elif response.status_code == 404:
                logger.warning(f"Event {event_id} not found on {self.name}, may already be deleted")
            else:
                response.raise_for_status()

        except Exception as e:
            logger.error(f"Error deleting event from {self.name}: {e}")
            raise
