#   -*- coding: utf-8 -*-
#
#   This file is part of SKALE Transaction Manager
#
#   Copyright (C) 2021 SKALE Labs
#
#   This program is free software: you can redistribute it and/or modify
#   it under the terms of the GNU Affero General Public License as published by
#   the Free Software Foundation, either version 3 of the License, or
#   (at your option) any later version.
#
#   This program is distributed in the hope that it will be useful,
#   but WITHOUT ANY WARRANTY; without even the implied warranty of
#   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#   GNU Affero General Public License for more details.
#
#   You should have received a copy of the GNU Affero General Public License
#   along with this program.  If not, see <https://www.gnu.org/licenses/>.

import logging
import os
import re
import sys
from logging import Formatter, Handler, StreamHandler
from logging.handlers import RotatingFileHandler
from typing import List
from urllib.parse import urlsplit

from requests.models import PreparedRequest

from .config import NODE_DATA_PATH, get_node_settings

LOG_FOLDER = os.path.join(NODE_DATA_PATH, 'log')
TM_LOG_PATH = os.path.join(LOG_FOLDER, 'tm.log')
TM_DEBUG_LOG_PATH = os.path.join(LOG_FOLDER, 'debug_tm.log')

LOG_FILE_SIZE_MB = 100
LOG_FILE_SIZE_BYTES = LOG_FILE_SIZE_MB * 1000000

LOG_BACKUP_COUNT = 3

LOG_FORMAT = '%(asctime)s [%(levelname)s] [%(module)s:%(lineno)d] %(message)s'

# Where each URL part may match, so a plain-word path like /eth is hidden only in URLs
_URL_END = r'(?![\w/-]|\.\w)'  # not inside a longer name: eth-mainnet, eth/, eth.py
_URL_PART_BOUNDS = {
    'IP': (r'(?<!\w)', r'(?!\w)'),  # also logged alone: HTTPSConnectionPool(host=...)
    'CREDENTIALS': (r'(?<=//)', r'(?=@)'),
    'PATH': (r'(?<=/)', _URL_END),
    'QUERY': (r'(?<=\?)', _URL_END),
    'FRAGMENT': (r'(?<=#)', _URL_END),
}


def _url_secrets(url: str) -> dict[str, str]:
    """Return the parts of url that can hold a secret, by kind."""
    parts = urlsplit(url)
    return {
        'IP': parts.hostname or '',
        'CREDENTIALS': parts.netloc.rpartition('@')[0],
        'PATH': parts.path.lstrip('/'),  # keep trailing '/': _URL_END rejects '/' after it
        'QUERY': parts.query,
        'FRAGMENT': parts.fragment,
    }


def _sent_url(url: str) -> str:
    """Return url as requests sends it and prints it in errors (e.g. '|' as '%7C')."""
    request = PreparedRequest()
    try:
        request.prepare_url(url, None)
    except ValueError:  # requests cannot send it at all
        return url
    return request.url or url


def compose_hiding_patterns() -> dict[str, str]:
    st = get_node_settings()
    placeholders: dict[tuple[str, str], str] = {}
    for label, url in (('SGX', str(st.sgx_url)), ('ETH', str(st.endpoint))):
        for spelling in (url, _sent_url(url)):
            for kind, secret in _url_secrets(spelling).items():
                if secret:
                    placeholders[kind, secret] = f'[{label}_{kind}]'
    # Longest first, so secrets are hidden whole
    patterns: dict[str, str] = {}
    for kind, secret in sorted(placeholders, key=lambda part: len(part[1]), reverse=True):
        before, after = _URL_PART_BOUNDS[kind]
        patterns[before + re.escape(secret) + after] = placeholders[kind, secret]
    patterns[r'NEK\:\w+'] = '[SGX_KEY]'
    return patterns


class HidingFormatter(Formatter):
    def __init__(self, log_format: str, patterns: dict) -> None:
        super().__init__(log_format)
        self._patterns: dict = patterns

    def _filter_sensitive(self, msg) -> str:
        for match, replacement in self._patterns.items():
            pat = re.compile(match)
            msg = pat.sub(replacement, msg)
        return msg

    def format(self, record) -> str:
        msg = super().format(record)
        return self._filter_sensitive(msg)

    def formatException(self, exc_info) -> str:
        msg = super().formatException(exc_info)
        return self._filter_sensitive(msg)

    def formatStack(self, stack_info) -> str:
        msg = super().formatStack(stack_info)
        return self._filter_sensitive(msg)


def init_logger() -> None:
    handlers: List[Handler] = []
    hiding_patterns = compose_hiding_patterns()
    formatter = HidingFormatter(LOG_FORMAT, hiding_patterns)

    f_handler = RotatingFileHandler(
        TM_LOG_PATH, maxBytes=LOG_FILE_SIZE_BYTES, backupCount=LOG_BACKUP_COUNT
    )
    f_handler.setFormatter(formatter)
    f_handler.setLevel(logging.INFO)
    handlers.append(f_handler)

    stream_handler = StreamHandler(sys.stderr)
    stream_handler.setFormatter(formatter)
    stream_handler.setLevel(logging.INFO)
    handlers.append(stream_handler)

    f_handler_debug = RotatingFileHandler(
        TM_DEBUG_LOG_PATH, maxBytes=LOG_FILE_SIZE_BYTES, backupCount=LOG_BACKUP_COUNT
    )
    f_handler_debug.setFormatter(formatter)
    f_handler_debug.setLevel(logging.DEBUG)
    handlers.append(f_handler_debug)

    logging.basicConfig(level=logging.INFO, handlers=handlers)
