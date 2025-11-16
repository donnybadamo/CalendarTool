"""
Configuration module for calendar sync tool.
Handles loading and validation of YAML configuration.
"""

import yaml
import os
from typing import Dict, List, Any
import logging

logger = logging.getLogger(__name__)


class ConfigurationError(Exception):
    """Raised when configuration is invalid."""
    pass


class Config:
    """Configuration manager for calendar sync tool."""

    def __init__(self, config_path: str = "config.yaml"):
        """Initialize configuration.

        Args:
            config_path: Path to YAML configuration file
        """
        self.config_path = config_path
        self.config = {}
        self.load()
        self.validate()

    def load(self):
        """Load configuration from YAML file."""
        if not os.path.exists(self.config_path):
            raise ConfigurationError(
                f"Configuration file not found: {self.config_path}\n"
                "Please copy config.example.yaml to config.yaml and configure it."
            )

        try:
            with open(self.config_path, 'r') as f:
                self.config = yaml.safe_load(f)
            logger.info(f"Loaded configuration from {self.config_path}")
        except yaml.YAMLError as e:
            raise ConfigurationError(f"Error parsing YAML configuration: {e}")
        except Exception as e:
            raise ConfigurationError(f"Error loading configuration: {e}")

    def validate(self):
        """Validate required configuration fields."""
        # Check required top-level sections
        required_sections = ['general', 'google_calendars', 'microsoft_calendars']
        for section in required_sections:
            if section not in self.config:
                raise ConfigurationError(f"Missing required section: {section}")

        # Validate general settings
        general = self.config['general']
        required_general = ['timezone', 'sync_interval', 'block_title', 'database_path']
        for field in required_general:
            if field not in general:
                raise ConfigurationError(f"Missing required field: general.{field}")

        # Validate at least one calendar is configured
        google_cals = self.config.get('google_calendars', [])
        ms_cals = self.config.get('microsoft_calendars', [])

        enabled_google = [c for c in google_cals if c.get('enabled', True)]
        enabled_ms = [c for c in ms_cals if c.get('enabled', True)]

        total_enabled = len(enabled_google) + len(enabled_ms)

        if total_enabled < 2:
            raise ConfigurationError(
                "At least 2 calendars must be enabled for syncing to work"
            )

        logger.info(f"Configuration validated: {len(enabled_google)} Google calendars, "
                   f"{len(enabled_ms)} Microsoft calendars")

    def get(self, key: str, default: Any = None) -> Any:
        """Get configuration value by dot-separated key.

        Args:
            key: Dot-separated key (e.g., 'general.timezone')
            default: Default value if key not found

        Returns:
            Configuration value
        """
        keys = key.split('.')
        value = self.config

        for k in keys:
            if isinstance(value, dict) and k in value:
                value = value[k]
            else:
                return default

        return value

    @property
    def timezone(self) -> str:
        """Get configured timezone."""
        return self.config['general']['timezone']

    @property
    def sync_interval(self) -> int:
        """Get sync interval in minutes."""
        return self.config['general']['sync_interval']

    @property
    def block_title(self) -> str:
        """Get block event title."""
        return self.config['general']['block_title']

    @property
    def preserve_titles(self) -> bool:
        """Check if original event titles should be preserved."""
        return self.config['general'].get('preserve_titles', False)

    @property
    def database_path(self) -> str:
        """Get database file path."""
        return self.config['general']['database_path']

    @property
    def log_path(self) -> str:
        """Get log file path."""
        return self.config['general'].get('log_path', 'logs/sync.log')

    @property
    def sync_days_past(self) -> int:
        """Get number of days to sync in the past."""
        return self.config['general'].get('sync_days_past', 7)

    @property
    def sync_days_future(self) -> int:
        """Get number of days to sync in the future."""
        return self.config['general'].get('sync_days_future', 90)

    @property
    def block_tag(self) -> str:
        """Get block event tag."""
        return self.config.get('sync', {}).get('block_tag', '[AUTO-BLOCK]')

    @property
    def sync_recurring(self) -> bool:
        """Check if recurring events should be synced."""
        return self.config.get('sync', {}).get('sync_recurring', True)

    @property
    def dry_run(self) -> bool:
        """Check if running in dry-run mode."""
        return self.config.get('sync', {}).get('dry_run', False)

    @property
    def log_level(self) -> str:
        """Get logging level."""
        return self.config.get('logging', {}).get('level', 'INFO')

    @property
    def max_retries(self) -> int:
        """Get maximum number of retries for API calls."""
        return self.config.get('error_handling', {}).get('max_retries', 5)

    @property
    def initial_retry_delay(self) -> int:
        """Get initial retry delay in seconds."""
        return self.config.get('error_handling', {}).get('initial_retry_delay', 1)

    @property
    def max_retry_delay(self) -> int:
        """Get maximum retry delay in seconds."""
        return self.config.get('error_handling', {}).get('max_retry_delay', 60)

    @property
    def stale_sync_alert_minutes(self) -> int:
        """Get stale sync alert threshold in minutes."""
        return self.config.get('error_handling', {}).get('stale_sync_alert_minutes', 30)

    def get_google_calendars(self) -> List[Dict[str, Any]]:
        """Get list of enabled Google calendars.

        Returns:
            List of Google calendar configurations
        """
        calendars = self.config.get('google_calendars', [])
        return [c for c in calendars if c.get('enabled', True)]

    def get_microsoft_calendars(self) -> List[Dict[str, Any]]:
        """Get list of enabled Microsoft calendars.

        Returns:
            List of Microsoft calendar configurations
        """
        calendars = self.config.get('microsoft_calendars', [])
        return [c for c in calendars if c.get('enabled', True)]

    def get_all_calendar_names(self) -> List[str]:
        """Get names of all enabled calendars.

        Returns:
            List of calendar names
        """
        names = []
        for cal in self.get_google_calendars():
            names.append(cal['name'])
        for cal in self.get_microsoft_calendars():
            names.append(cal['name'])
        return names

    def get_calendar_config(self, name: str) -> Dict[str, Any]:
        """Get configuration for a specific calendar by name.

        Args:
            name: Calendar name

        Returns:
            Calendar configuration dictionary

        Raises:
            ConfigurationError: If calendar not found
        """
        for cal in self.get_google_calendars():
            if cal['name'] == name:
                cal['type'] = 'google'
                return cal

        for cal in self.get_microsoft_calendars():
            if cal['name'] == name:
                cal['type'] = 'microsoft'
                return cal

        raise ConfigurationError(f"Calendar not found: {name}")
