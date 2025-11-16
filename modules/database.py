"""
Database module for calendar sync tool.
Handles SQLite database operations for tracking events and sync state.
"""

import sqlite3
import hashlib
import json
from datetime import datetime
from typing import Optional, List, Dict, Any
import logging

logger = logging.getLogger(__name__)


class SyncDatabase:
    """Manages SQLite database for calendar sync state."""

    def __init__(self, db_path: str):
        """Initialize database connection.

        Args:
            db_path: Path to SQLite database file
        """
        self.db_path = db_path
        self.conn = None
        self._connect()
        self._create_tables()

    def _connect(self):
        """Establish database connection."""
        try:
            self.conn = sqlite3.connect(self.db_path)
            self.conn.row_factory = sqlite3.Row
            logger.info(f"Connected to database: {self.db_path}")
        except sqlite3.Error as e:
            logger.error(f"Database connection error: {e}")
            raise

    def _create_tables(self):
        """Create database tables if they don't exist."""
        cursor = self.conn.cursor()

        # Events table - stores all source events
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL,
                calendar_name TEXT NOT NULL,
                calendar_type TEXT NOT NULL,
                event_hash TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                is_all_day INTEGER NOT NULL,
                is_recurring INTEGER NOT NULL,
                title TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_synced TEXT NOT NULL,
                UNIQUE(event_id, calendar_name)
            )
        """)

        # Blocking events table - tracks which blocking events were created
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS blocking_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_event_id INTEGER NOT NULL,
                target_calendar_name TEXT NOT NULL,
                target_event_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (source_event_id) REFERENCES events(id) ON DELETE CASCADE,
                UNIQUE(source_event_id, target_calendar_name)
            )
        """)

        # Sync status table - tracks last successful sync for each calendar
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS sync_status (
                calendar_name TEXT PRIMARY KEY,
                last_sync_time TEXT NOT NULL,
                last_sync_status TEXT NOT NULL,
                error_message TEXT
            )
        """)

        # Create indices for performance
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_events_hash
            ON events(event_hash)
        """)

        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_events_calendar
            ON events(calendar_name)
        """)

        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_blocking_source
            ON blocking_events(source_event_id)
        """)

        self.conn.commit()
        logger.info("Database tables created/verified")

    @staticmethod
    def calculate_event_hash(start_time: str, end_time: str, calendar_name: str) -> str:
        """Calculate hash for event deduplication.

        Args:
            start_time: Event start time (ISO format)
            end_time: Event end time (ISO format)
            calendar_name: Source calendar name

        Returns:
            SHA256 hash string
        """
        hash_input = f"{start_time}|{end_time}|{calendar_name}"
        return hashlib.sha256(hash_input.encode()).hexdigest()

    def get_or_create_event(self, event_data: Dict[str, Any]) -> int:
        """Get existing event or create new one.

        Args:
            event_data: Dictionary containing event information

        Returns:
            Event database ID
        """
        cursor = self.conn.cursor()
        now = datetime.utcnow().isoformat()

        event_hash = self.calculate_event_hash(
            event_data['start_time'],
            event_data['end_time'],
            event_data['calendar_name']
        )

        # Check if event exists
        cursor.execute("""
            SELECT id FROM events
            WHERE event_id = ? AND calendar_name = ?
        """, (event_data['event_id'], event_data['calendar_name']))

        result = cursor.fetchone()

        if result:
            # Update existing event
            event_id = result[0]
            cursor.execute("""
                UPDATE events SET
                    event_hash = ?,
                    start_time = ?,
                    end_time = ?,
                    is_all_day = ?,
                    is_recurring = ?,
                    title = ?,
                    updated_at = ?,
                    last_synced = ?
                WHERE id = ?
            """, (
                event_hash,
                event_data['start_time'],
                event_data['end_time'],
                1 if event_data['is_all_day'] else 0,
                1 if event_data.get('is_recurring', False) else 0,
                event_data.get('title'),
                now,
                now,
                event_id
            ))
            logger.debug(f"Updated event {event_id} in database")
        else:
            # Create new event
            cursor.execute("""
                INSERT INTO events (
                    event_id, calendar_name, calendar_type, event_hash,
                    start_time, end_time, is_all_day, is_recurring, title,
                    created_at, updated_at, last_synced
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                event_data['event_id'],
                event_data['calendar_name'],
                event_data['calendar_type'],
                event_hash,
                event_data['start_time'],
                event_data['end_time'],
                1 if event_data['is_all_day'] else 0,
                1 if event_data.get('is_recurring', False) else 0,
                event_data.get('title'),
                now,
                now,
                now
            ))
            event_id = cursor.lastrowid
            logger.debug(f"Created new event {event_id} in database")

        self.conn.commit()
        return event_id

    def get_blocking_event(self, source_event_id: int, target_calendar: str) -> Optional[str]:
        """Get blocking event ID for a source event and target calendar.

        Args:
            source_event_id: Source event database ID
            target_calendar: Target calendar name

        Returns:
            Target event ID if exists, None otherwise
        """
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT target_event_id FROM blocking_events
            WHERE source_event_id = ? AND target_calendar_name = ?
        """, (source_event_id, target_calendar))

        result = cursor.fetchone()
        return result[0] if result else None

    def create_blocking_event(self, source_event_id: int, target_calendar: str,
                            target_event_id: str):
        """Record a new blocking event.

        Args:
            source_event_id: Source event database ID
            target_calendar: Target calendar name
            target_event_id: ID of created blocking event on target calendar
        """
        cursor = self.conn.cursor()
        now = datetime.utcnow().isoformat()

        cursor.execute("""
            INSERT OR REPLACE INTO blocking_events (
                source_event_id, target_calendar_name, target_event_id,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?)
        """, (source_event_id, target_calendar, target_event_id, now, now))

        self.conn.commit()
        logger.debug(f"Created blocking event record: source={source_event_id}, "
                    f"target_calendar={target_calendar}, target_event={target_event_id}")

    def update_blocking_event(self, source_event_id: int, target_calendar: str,
                            target_event_id: str):
        """Update an existing blocking event record.

        Args:
            source_event_id: Source event database ID
            target_calendar: Target calendar name
            target_event_id: Updated event ID on target calendar
        """
        cursor = self.conn.cursor()
        now = datetime.utcnow().isoformat()

        cursor.execute("""
            UPDATE blocking_events
            SET target_event_id = ?, updated_at = ?
            WHERE source_event_id = ? AND target_calendar_name = ?
        """, (target_event_id, now, source_event_id, target_calendar))

        self.conn.commit()
        logger.debug(f"Updated blocking event: source={source_event_id}, "
                    f"target_calendar={target_calendar}")

    def delete_event(self, event_id: str, calendar_name: str) -> List[Dict[str, str]]:
        """Delete an event and return its blocking events for cleanup.

        Args:
            event_id: Event ID from calendar
            calendar_name: Calendar name

        Returns:
            List of blocking events to delete from calendars
        """
        cursor = self.conn.cursor()

        # Get the database ID first
        cursor.execute("""
            SELECT id FROM events
            WHERE event_id = ? AND calendar_name = ?
        """, (event_id, calendar_name))

        result = cursor.fetchone()
        if not result:
            return []

        db_event_id = result[0]

        # Get all blocking events created from this source event
        cursor.execute("""
            SELECT target_calendar_name, target_event_id
            FROM blocking_events
            WHERE source_event_id = ?
        """, (db_event_id,))

        blocking_events = [
            {'calendar': row[0], 'event_id': row[1]}
            for row in cursor.fetchall()
        ]

        # Delete the source event (cascades to blocking_events)
        cursor.execute("""
            DELETE FROM events
            WHERE id = ?
        """, (db_event_id,))

        self.conn.commit()
        logger.info(f"Deleted event {event_id} from {calendar_name}, "
                   f"found {len(blocking_events)} blocking events to clean up")

        return blocking_events

    def get_all_events(self, calendar_name: Optional[str] = None) -> List[Dict[str, Any]]:
        """Get all events, optionally filtered by calendar.

        Args:
            calendar_name: Optional calendar name to filter by

        Returns:
            List of event dictionaries
        """
        cursor = self.conn.cursor()

        if calendar_name:
            cursor.execute("""
                SELECT * FROM events WHERE calendar_name = ?
                ORDER BY start_time
            """, (calendar_name,))
        else:
            cursor.execute("SELECT * FROM events ORDER BY start_time")

        return [dict(row) for row in cursor.fetchall()]

    def get_events_for_sync(self, exclude_calendar: str) -> List[Dict[str, Any]]:
        """Get all events except those from specified calendar.

        Args:
            exclude_calendar: Calendar to exclude (the one we're syncing to)

        Returns:
            List of event dictionaries
        """
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT * FROM events
            WHERE calendar_name != ?
            ORDER BY start_time
        """, (exclude_calendar,))

        return [dict(row) for row in cursor.fetchall()]

    def update_sync_status(self, calendar_name: str, status: str,
                          error_message: Optional[str] = None):
        """Update sync status for a calendar.

        Args:
            calendar_name: Calendar name
            status: Status string (SUCCESS, ERROR, etc.)
            error_message: Optional error message
        """
        cursor = self.conn.cursor()
        now = datetime.utcnow().isoformat()

        cursor.execute("""
            INSERT OR REPLACE INTO sync_status (
                calendar_name, last_sync_time, last_sync_status, error_message
            ) VALUES (?, ?, ?, ?)
        """, (calendar_name, now, status, error_message))

        self.conn.commit()
        logger.debug(f"Updated sync status for {calendar_name}: {status}")

    def get_sync_status(self, calendar_name: str) -> Optional[Dict[str, Any]]:
        """Get sync status for a calendar.

        Args:
            calendar_name: Calendar name

        Returns:
            Status dictionary or None
        """
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT * FROM sync_status WHERE calendar_name = ?
        """, (calendar_name,))

        result = cursor.fetchone()
        return dict(result) if result else None

    def get_stale_calendars(self, minutes: int) -> List[str]:
        """Get calendars that haven't synced successfully in specified minutes.

        Args:
            minutes: Number of minutes to consider stale

        Returns:
            List of calendar names
        """
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT calendar_name FROM sync_status
            WHERE (julianday('now') - julianday(last_sync_time)) * 24 * 60 > ?
        """, (minutes,))

        return [row[0] for row in cursor.fetchall()]

    def close(self):
        """Close database connection."""
        if self.conn:
            self.conn.close()
            logger.info("Database connection closed")

    def __enter__(self):
        """Context manager entry."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit."""
        self.close()
