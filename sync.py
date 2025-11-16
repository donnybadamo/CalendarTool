#!/usr/bin/env python3
"""
Calendar Sync Tool - Main Script
Synchronizes events across multiple Google and Microsoft calendars.
"""

import os
import sys
import argparse
import logging
import time
from datetime import datetime
import schedule

# Add modules to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from modules.config import Config, ConfigurationError
from modules.database import SyncDatabase
from modules.sync_engine import SyncEngine


def setup_logging(config: Config):
    """Set up logging configuration.

    Args:
        config: Configuration object
    """
    log_path = config.log_path
    log_level = getattr(logging, config.log_level.upper(), logging.INFO)

    # Create logs directory
    os.makedirs(os.path.dirname(log_path), exist_ok=True)

    # Configure logging
    logging.basicConfig(
        level=log_level,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler(log_path),
            logging.StreamHandler(sys.stdout)
        ]
    )

    logger = logging.getLogger(__name__)
    logger.info("Logging initialized")
    logger.info(f"Log file: {log_path}")
    logger.info(f"Log level: {config.log_level}")

    return logger


def run_sync(engine: SyncEngine, dry_run: bool = False):
    """Run a sync cycle.

    Args:
        engine: Sync engine instance
        dry_run: If True, preview changes without making them
    """
    logger = logging.getLogger(__name__)

    try:
        logger.info(f"Starting sync at {datetime.now()}")
        results = engine.full_sync(dry_run=dry_run)

        # Check for stale calendars
        engine.check_stale_calendars()

        return results

    except Exception as e:
        logger.error(f"Sync failed with error: {e}", exc_info=True)
        return None


def main():
    """Main function."""
    parser = argparse.ArgumentParser(
        description='Calendar Sync Tool - Sync events across multiple calendars',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Run one-time sync
  python sync.py

  # Run continuous sync (every 10 minutes by default)
  python sync.py --daemon

  # Dry run to preview changes
  python sync.py --dry-run

  # Full sync with custom config
  python sync.py --config my_config.yaml --full-sync

  # Sync specific calendar only
  python sync.py --calendar "Personal Gmail"
        """
    )

    parser.add_argument(
        '--config',
        default='config.yaml',
        help='Path to configuration file (default: config.yaml)'
    )
    parser.add_argument(
        '--daemon',
        action='store_true',
        help='Run as daemon with scheduled syncs'
    )
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='Preview changes without making them'
    )
    parser.add_argument(
        '--full-sync',
        action='store_true',
        help='Force full sync (default for first run)'
    )
    parser.add_argument(
        '--interval',
        type=int,
        help='Sync interval in minutes (overrides config)'
    )
    parser.add_argument(
        '--calendar',
        help='Sync only specific calendar by name'
    )

    args = parser.parse_args()

    # Load configuration
    try:
        config = Config(args.config)
    except ConfigurationError as e:
        print(f"Configuration error: {e}")
        return 1

    # Override dry run from config if specified
    dry_run = args.dry_run or config.dry_run

    # Set up logging
    logger = setup_logging(config)

    logger.info("=" * 80)
    logger.info("Calendar Sync Tool Starting")
    logger.info("=" * 80)
    logger.info(f"Configuration: {args.config}")
    logger.info(f"Timezone: {config.timezone}")
    logger.info(f"Sync interval: {args.interval or config.sync_interval} minutes")
    logger.info(f"Dry run: {dry_run}")
    logger.info(f"Calendars: {', '.join(config.get_all_calendar_names())}")

    # Initialize database
    try:
        db = SyncDatabase(config.database_path)
        logger.info(f"Database: {config.database_path}")
    except Exception as e:
        logger.error(f"Failed to initialize database: {e}")
        return 1

    # Initialize sync engine
    try:
        engine = SyncEngine(config, db)
    except Exception as e:
        logger.error(f"Failed to initialize sync engine: {e}")
        return 1

    # Run sync
    if args.daemon:
        # Daemon mode - continuous sync
        sync_interval = args.interval or config.sync_interval

        logger.info(f"Running in daemon mode, syncing every {sync_interval} minutes")
        logger.info("Press Ctrl+C to stop")

        # Schedule sync job
        schedule.every(sync_interval).minutes.do(run_sync, engine=engine, dry_run=dry_run)

        # Run initial sync
        run_sync(engine, dry_run)

        # Keep running
        try:
            while True:
                schedule.run_pending()
                time.sleep(60)  # Check every minute
        except KeyboardInterrupt:
            logger.info("Stopped by user")

    else:
        # One-time sync
        logger.info("Running one-time sync")
        results = run_sync(engine, dry_run)

        if results:
            logger.info("Sync completed successfully")
            return 0
        else:
            logger.error("Sync failed")
            return 1

    return 0


if __name__ == '__main__':
    sys.exit(main())
