#!/usr/bin/env python3
"""
System Logger Utility

Centralized logging for all toolkit operations. Logs to dated files with
automatic rotation when size threshold is exceeded.

Usage:
    python scripts/logger.py --level info --message "Market data fetched for AAPL"
    python scripts/logger.py --level error --message "API failure" --details "Rate limit exceeded"

Log Levels: debug, info, warning, error, critical
"""

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path


class ToolkitLogger:
    """Centralized logging utility for investment toolkit"""
    
    # Log level priorities
    LEVELS = {
        'debug': 10,
        'info': 20,
        'warning': 30,
        'error': 40,
        'critical': 50
    }
    
    # Maximum log file size before rotation (10 MB)
    MAX_LOG_SIZE = 10 * 1024 * 1024
    
    def __init__(self, log_dir='logs/system', min_level='info'):
        """
        Initialize logger
        
        Args:
            log_dir: Directory for log files
            min_level: Minimum log level to record
        """
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.min_level = self.LEVELS.get(min_level.lower(), 20)
    
    def _get_log_file(self):
        """Get current log file path (dated)"""
        today = datetime.now().strftime('%Y-%m-%d')
        return self.log_dir / f"{today}.log"
    
    def _rotate_if_needed(self, log_file):
        """Rotate log file if it exceeds size threshold"""
        if not log_file.exists():
            return
        
        if log_file.stat().st_size > self.MAX_LOG_SIZE:
            # Rotate: rename to .log.1, .log.2, etc.
            counter = 1
            while True:
                rotated_name = log_file.with_suffix(f'.log.{counter}')
                if not rotated_name.exists():
                    log_file.rename(rotated_name)
                    break
                counter += 1
    
    def log(self, level, message, details=None, context=None):
        """
        Write log entry
        
        Args:
            level: Log level (debug, info, warning, error, critical)
            message: Main log message
            details: Optional additional details
            context: Optional context dictionary
        
        Returns:
            dict: Log entry that was written
        """
        level = level.lower()
        if self.LEVELS.get(level, 0) < self.min_level:
            return None
        
        # Create log entry
        entry = {
            'timestamp': datetime.now().isoformat(),
            'level': level.upper(),
            'message': message
        }
        
        if details:
            entry['details'] = details
        
        if context:
            entry['context'] = context
        
        # Get log file and rotate if needed
        log_file = self._get_log_file()
        self._rotate_if_needed(log_file)
        
        # Format log line
        log_line = f"{entry['timestamp']} [{entry['level']}] {entry['message']}"
        if details:
            log_line += f"\n  Details: {details}"
        if context:
            log_line += f"\n  Context: {json.dumps(context)}"
        
        # Write to file
        with open(log_file, 'a', encoding='utf-8') as f:
            f.write(log_line + '\n')
        
        return entry
    
    def debug(self, message, **kwargs):
        """Log debug message"""
        return self.log('debug', message, **kwargs)
    
    def info(self, message, **kwargs):
        """Log info message"""
        return self.log('info', message, **kwargs)
    
    def warning(self, message, **kwargs):
        """Log warning message"""
        return self.log('warning', message, **kwargs)
    
    def error(self, message, **kwargs):
        """Log error message"""
        return self.log('error', message, **kwargs)
    
    def critical(self, message, **kwargs):
        """Log critical message"""
        return self.log('critical', message, **kwargs)


def main():
    """Command-line interface"""
    parser = argparse.ArgumentParser(
        description='System logger for investment toolkit'
    )
    parser.add_argument(
        '--level',
        required=True,
        choices=['debug', 'info', 'warning', 'error', 'critical'],
        help='Log level'
    )
    parser.add_argument(
        '--message',
        required=True,
        help='Log message'
    )
    parser.add_argument(
        '--details',
        help='Additional details'
    )
    parser.add_argument(
        '--context',
        help='Context as JSON string'
    )
    parser.add_argument(
        '--log-dir',
        default='logs/system',
        help='Log directory (default: logs/system)'
    )
    
    args = parser.parse_args()
    
    # Parse context if provided
    context = None
    if args.context:
        try:
            context = json.loads(args.context)
        except json.JSONDecodeError as e:
            print(f"Error: Invalid JSON in context: {e}", file=sys.stderr)
            sys.exit(1)
    
    # Create logger and log message
    logger = ToolkitLogger(log_dir=args.log_dir)
    entry = logger.log(
        level=args.level,
        message=args.message,
        details=args.details,
        context=context
    )
    
    # Output to stdout as JSON
    if entry:
        print(json.dumps(entry, indent=2))
    
    return 0


if __name__ == '__main__':
    sys.exit(main())
