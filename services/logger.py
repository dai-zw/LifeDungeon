import logging
import sys
import os
from pathlib import Path
from datetime import datetime

LOG_DIR = Path(__file__).resolve().parent.parent.parent / 'logs'
LOG_DIR.mkdir(parents=True, exist_ok=True)

LOG_FILE = LOG_DIR / f"backend_{datetime.now().strftime('%Y%m%d')}.log"

LEVEL_COLORS = {
    'DEBUG': '\033[90m',
    'INFO': '\033[36m',
    'SUCCESS': '\033[32m',
    'WARNING': '\033[33m',
    'ERROR': '\033[31m',
    'CRITICAL': '\033[1;31m',
}
LEVEL_ICONS = {
    'DEBUG': '◇',
    'INFO': '●',
    'SUCCESS': '✓',
    'WARNING': '▲',
    'ERROR': '✗',
    'CRITICAL': '‼',
}
RESET = '\033[0m'
TIMESTAMP_COLOR = '\033[90m'
MODULE_COLOR = '\033[35m'

SUCCESS = 25
logging.addLevelName(SUCCESS, 'SUCCESS')


class ColoredFormatter(logging.Formatter):
    def format(self, record):
        level_name = record.levelname
        color = LEVEL_COLORS.get(level_name, '')
        icon = LEVEL_ICONS.get(level_name, ' ')

        ts = datetime.fromtimestamp(record.created).strftime('%H:%M:%S')

        parts = [
            f'{TIMESTAMP_COLOR}{ts}{RESET}',
            f'{color}{icon} {record.levelname:<8}{RESET}',
            f'{MODULE_COLOR}[{record.name}]{RESET}',
            record.getMessage(),
        ]

        return ' '.join(parts)


class FileFormatter(logging.Formatter):
    def format(self, record):
        ts = datetime.fromtimestamp(record.created).strftime('%Y-%m-%d %H:%M:%S')
        line = f'{ts} | {record.levelname:<8} | [{record.name}] | {record.getMessage()}'
        if record.exc_info and record.exc_info[1]:
            line += f'\n  Exception: {record.exc_info[1]}'
        return line


def _setup_logger(logger: logging.Logger, level=logging.DEBUG):
    logger.setLevel(level)
    logger.handlers.clear()

    console = logging.StreamHandler(sys.stdout)
    console.setLevel(logging.DEBUG)
    console.setFormatter(ColoredFormatter())
    logger.addHandler(console)

    file_handler = logging.FileHandler(str(LOG_FILE), encoding='utf-8')
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(FileFormatter())
    logger.addHandler(file_handler)


def get_logger(name: str) -> logging.Logger:
    """Get a logger with abbreviated module path, e.g. 'services.deepseek'"""
    short_name = name
    for prefix in ['services.', 'routes.']:
        if name.startswith(prefix):
            short_name = name[len(prefix):]
            break
    logger = logging.getLogger(short_name)
    if not logger.handlers:
        _setup_logger(logger)
    return logger


def success(self, msg, *args, **kwargs):
    if self.isEnabledFor(SUCCESS):
        self._log(SUCCESS, msg, args, **kwargs)


logging.Logger.success = success

_root = get_logger('app')
_root.success(f'日志系统初始化  文件: {LOG_FILE}')
