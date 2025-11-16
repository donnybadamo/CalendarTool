"""
Sync engine for calendar synchronization.
Orchestrates syncing events across multiple calendars.
"""

from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional
import logging
import pytz

from modules.database import SyncDatabase
from modules.google_calendar import GoogleCalendarAPI
from modules.microsoft_calendar import MicrosoftCalendarAPI
from modules.config import Config

logger = logging.getLogger(__name__)


class SyncEngine:
    """Main synchronization engine for calendar events."""

    def __init__(self, config: Config, db: SyncDatabase):
        """Initialize sync engine.

        Args:
            config: Configuration object
            db: Database object
        """
        self.config = config
        self.db = db
        self.calendars = {}
        self.timezone = pytz.timezone(config.timezone)
        self._initialize_calendars()

    def _initialize_calendars(self):
        """Initialize calendar API clients."""
        # Initialize Google calendars
        for cal_config in self.config.get_google_calendars():
            try:
                calendar = GoogleCalendarAPI(cal_config, self.config.timezone)
                self.calendars[cal_config['name']] = calendar
                logger.info(f"Initialized Google calendar: {cal_config['name']}")
            except Exception as e:
                logger.error(f"Failed to initialize {cal_config['name']}: {e}")

        # Initialize Microsoft calendars
        for cal_config in self.config.get_microsoft_calendars():
            try:
                calendar = MicrosoftCalendarAPI(cal_config, self.config.timezone)
                self.calendars[cal_config['name']] = calendar
                logger.info(f"Initialized Microsoft calendar: {cal_config['name']}")
            except Exception as e:
                logger.error(f"Failed to initialize {cal_config['name']}: {e}")

        logger.info(f"Initialized {len(self.calendars)} calendars")

    def get_sync_time_range(self) -> tuple[datetime, datetime]:
        """Get time range for syncing events.

        Returns:
            Tuple of (time_min, time_max) as timezone-aware datetimes
        """
        now = datetime.now(self.timezone)

        time_min = now - timedelta(days=self.config.sync_days_past)
        time_max = now + timedelta(days=self.config.sync_days_future)

        return time_min, time_max

    def fetch_calendar_events(self, calendar_name: str) -> List[Dict[str, Any]]:
        """Fetch events from a specific calendar.

        Args:
            calendar_name: Name of calendar to fetch from

        Returns:
            List of events
        """
        if calendar_name not in self.calendars:
            logger.error(f"Calendar not found: {calendar_name}")
            return []

        try:
            calendar = self.calendars[calendar_name]
            time_min, time_max = self.get_sync_time_range()

            events = calendar.get_events(time_min, time_max)

            # Filter out recurring events if not enabled
            if not self.config.sync_recurring:
                events = [e for e in events if not e.get('is_recurring', False)]

            logger.info(f"Fetched {len(events)} events from {calendar_name}")
            return events

        except Exception as e:
            logger.error(f"Error fetching events from {calendar_name}: {e}")
            self.db.update_sync_status(calendar_name, 'ERROR', str(e))
            return []

    def sync_calendar(self, calendar_name: str, dry_run: bool = False) -> Dict[str, int]:
        """Sync events TO a specific calendar (create blocking events).

        Args:
            calendar_name: Name of calendar to sync to
            dry_run: If True, only preview changes without making them

        Returns:
            Dictionary with sync statistics
        """
        stats = {
            'created': 0,
            'updated': 0,
            'deleted': 0,
            'errors': 0
        }

        if calendar_name not in self.calendars:
            logger.error(f"Calendar not found: {calendar_name}")
            return stats

        try:
            target_calendar = self.calendars[calendar_name]

            # Get all events from OTHER calendars
            source_events = self.db.get_events_for_sync(exclude_calendar=calendar_name)

            logger.info(f"Syncing {len(source_events)} events to {calendar_name}")

            for source_event in source_events:
                try:
                    # Check if blocking event already exists
                    blocking_event_id = self.db.get_blocking_event(
                        source_event['id'],
                        calendar_name
                    )

                    # Determine block title
                    if self.config.preserve_titles:
                        block_title = source_event['title']
                    else:
                        block_title = self.config.block_title

                    if blocking_event_id:
                        # Update existing blocking event
                        if not dry_run:
                            target_calendar.update_blocking_event(
                                blocking_event_id,
                                source_event,
                                block_title,
                                self.config.block_tag
                            )
                        stats['updated'] += 1
                        logger.debug(f"Updated blocking event on {calendar_name}")
                    else:
                        # Create new blocking event
                        if not dry_run:
                            created_id = target_calendar.create_blocking_event(
                                source_event,
                                block_title,
                                self.config.block_tag
                            )
                            self.db.create_blocking_event(
                                source_event['id'],
                                calendar_name,
                                created_id
                            )
                        stats['created'] += 1
                        logger.debug(f"Created blocking event on {calendar_name}")

                except Exception as e:
                    logger.error(f"Error syncing event to {calendar_name}: {e}")
                    stats['errors'] += 1

            # Update sync status
            if not dry_run:
                self.db.update_sync_status(calendar_name, 'SUCCESS')

            logger.info(f"Sync to {calendar_name} complete: {stats}")
            return stats

        except Exception as e:
            logger.error(f"Error syncing to {calendar_name}: {e}")
            self.db.update_sync_status(calendar_name, 'ERROR', str(e))
            stats['errors'] += 1
            return stats

    def update_calendar_events(self, calendar_name: str, dry_run: bool = False) -> Dict[str, int]:
        """Update database with current events from a calendar.

        Args:
            calendar_name: Name of calendar to update from
            dry_run: If True, only preview changes

        Returns:
            Dictionary with update statistics
        """
        stats = {
            'added': 0,
            'updated': 0,
            'deleted': 0,
            'errors': 0
        }

        try:
            # Fetch current events from calendar
            current_events = self.fetch_calendar_events(calendar_name)

            # Get existing events from database
            db_events = self.db.get_all_events(calendar_name)
            db_event_ids = {e['event_id'] for e in db_events}

            # Track current event IDs
            current_event_ids = set()

            # Process current events
            for event in current_events:
                current_event_ids.add(event['event_id'])

                if not dry_run:
                    event_id = self.db.get_or_create_event(event)

                    if event['event_id'] in db_event_ids:
                        stats['updated'] += 1
                    else:
                        stats['added'] += 1
                else:
                    if event['event_id'] in db_event_ids:
                        stats['updated'] += 1
                    else:
                        stats['added'] += 1

            # Find deleted events (in DB but not in current fetch)
            deleted_event_ids = db_event_ids - current_event_ids

            for event_id in deleted_event_ids:
                if not dry_run:
                    # Delete event and get blocking events to clean up
                    blocking_events = self.db.delete_event(event_id, calendar_name)

                    # Delete blocking events from target calendars
                    for blocking in blocking_events:
                        target_cal_name = blocking['calendar']
                        target_event_id = blocking['event_id']

                        if target_cal_name in self.calendars:
                            try:
                                self.calendars[target_cal_name].delete_event(target_event_id)
                                logger.debug(f"Deleted blocking event from {target_cal_name}")
                            except Exception as e:
                                logger.error(f"Error deleting blocking event: {e}")

                stats['deleted'] += 1

            logger.info(f"Updated {calendar_name} events in database: {stats}")
            return stats

        except Exception as e:
            logger.error(f"Error updating events from {calendar_name}: {e}")
            stats['errors'] += 1
            return stats

    def full_sync(self, dry_run: bool = False) -> Dict[str, Any]:
        """Perform full synchronization across all calendars.

        Args:
            dry_run: If True, only preview changes

        Returns:
            Dictionary with sync statistics for all calendars
        """
        logger.info("=" * 60)
        logger.info("Starting full sync")
        if dry_run:
            logger.info("DRY RUN MODE - No changes will be made")
        logger.info("=" * 60)

        results = {}
        total_stats = {
            'calendars_synced': 0,
            'calendars_failed': 0,
            'total_created': 0,
            'total_updated': 0,
            'total_deleted': 0,
            'total_errors': 0
        }

        # Step 1: Update all calendar events in database
        logger.info("Step 1: Fetching events from all calendars...")
        for calendar_name in self.calendars.keys():
            logger.info(f"Updating events from {calendar_name}...")
            update_stats = self.update_calendar_events(calendar_name, dry_run)
            results[f"{calendar_name}_update"] = update_stats

        # Step 2: Sync blocking events to all calendars
        logger.info("Step 2: Creating/updating blocking events...")
        for calendar_name in self.calendars.keys():
            logger.info(f"Syncing blocking events to {calendar_name}...")
            sync_stats = self.sync_calendar(calendar_name, dry_run)
            results[f"{calendar_name}_sync"] = sync_stats

            total_stats['total_created'] += sync_stats['created']
            total_stats['total_updated'] += sync_stats['updated']
            total_stats['total_deleted'] += sync_stats['deleted']
            total_stats['total_errors'] += sync_stats['errors']

            if sync_stats['errors'] == 0:
                total_stats['calendars_synced'] += 1
            else:
                total_stats['calendars_failed'] += 1

        logger.info("=" * 60)
        logger.info("Full sync complete")
        logger.info(f"Calendars synced: {total_stats['calendars_synced']}")
        logger.info(f"Calendars failed: {total_stats['calendars_failed']}")
        logger.info(f"Events created: {total_stats['total_created']}")
        logger.info(f"Events updated: {total_stats['total_updated']}")
        logger.info(f"Events deleted: {total_stats['total_deleted']}")
        logger.info(f"Errors: {total_stats['total_errors']}")
        logger.info("=" * 60)

        results['totals'] = total_stats
        return results

    def check_stale_calendars(self):
        """Check for calendars that haven't synced recently and log warnings."""
        stale_minutes = self.config.stale_sync_alert_minutes
        stale_calendars = self.db.get_stale_calendars(stale_minutes)

        if stale_calendars:
            logger.warning(f"Found {len(stale_calendars)} calendars that haven't synced "
                         f"in {stale_minutes}+ minutes:")
            for cal_name in stale_calendars:
                status = self.db.get_sync_status(cal_name)
                if status:
                    logger.warning(f"  - {cal_name}: last sync {status['last_sync_time']}, "
                                 f"status: {status['last_sync_status']}")
                    if status.get('error_message'):
                        logger.warning(f"    Error: {status['error_message']}")
