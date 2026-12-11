import logging
import sys
from types import SimpleNamespace
from unittest import mock

import requests
from pydantic import AnyUrl
from urllib3 import HTTPSConnectionPool
from urllib3.exceptions import MaxRetryError

from transaction_manager import log

SGX_URL = (
    'https://qauser:qapassword1234567@192.0.2.10:1026/qapathsegment12345678?auth=qaauthvalue123456'
)
ETH_URL = 'https://eth-mainnet.g.alchemy.com/v2/alchsecretkey0123456789'
SECRETS = ('qauser', 'qapassword', 'qapathsegment', 'qaauthvalue', 'alchsecretkey')
# plain-word paths, as in https://rpc.ankr.com/eth
WORD_PATHS = {'sgx_url': 'https://192.0.2.10:1026/base/', 'eth_url': 'https://rpc.ankr.com/eth'}


def make_formatter(
    sgx_url: str = SGX_URL, eth_url: str = ETH_URL, log_format: str = '%(message)s'
) -> log.HidingFormatter:
    st = SimpleNamespace(sgx_url=AnyUrl(sgx_url), endpoint=AnyUrl(eth_url))
    with mock.patch.object(log, 'get_node_settings', return_value=st):
        return log.HidingFormatter(log_format, log.compose_hiding_patterns())


def fmt(formatter: log.HidingFormatter, msg: str, *args, exc_info=None) -> str:
    record = logging.LogRecord('tm', logging.INFO, __file__, 1, msg, args, exc_info)
    return formatter.format(record)


def test_hides_sgx_url_secrets():
    out = fmt(make_formatter(), 'Initializing sgx wallet %s', str(AnyUrl(SGX_URL)))
    assert out == (
        'Initializing sgx wallet https://[SGX_CREDENTIALS]@[SGX_IP]:1026/[SGX_PATH]?[SGX_QUERY]'
    )


def test_hides_eth_key_in_path():
    out = fmt(make_formatter(), 'Returning a list of endpoints: %s', [str(AnyUrl(ETH_URL))])
    assert out == "Returning a list of endpoints: ['https://[ETH_IP]/[ETH_PATH]']"


def test_hides_secrets_in_tracebacks():
    # urllib3 prints only /path?query
    pool = HTTPSConnectionPool('192.0.2.10', 1026)
    try:
        raise MaxRetryError(pool, '/qapathsegment12345678?auth=qaauthvalue123456')
    except MaxRetryError:
        out = fmt(make_formatter(), 'Connection to server failed', exc_info=sys.exc_info())
    assert "HTTPSConnectionPool(host='[SGX_IP]', port=1026)" in out
    assert 'url: /[SGX_PATH]?[SGX_QUERY]' in out
    assert not any(secret in out for secret in SECRETS)


def test_hides_secrets_as_requests_sends_them():
    # requests sends '|' as '%7C'
    url = 'https://192.0.2.10:1026/key|1?auth=a|b'
    prepared = requests.Request('POST', str(AnyUrl(url))).prepare()
    formatter = make_formatter(sgx_url=url)
    assert fmt(formatter, prepared.url) == 'https://[SGX_IP]:1026/[SGX_PATH]?[SGX_QUERY]'
    assert fmt(formatter, prepared.path_url) == '/[SGX_PATH]?[SGX_QUERY]'


def test_word_like_paths_are_hidden_in_urls():
    formatter = make_formatter(**WORD_PATHS)
    assert fmt(formatter, 'Could not connect to https://rpc.ankr.com/eth. Error: boom') == (
        'Could not connect to https://[ETH_IP]/[ETH_PATH]. Error: boom'
    )
    assert fmt(formatter, 'Returning a list of endpoints: %s', ['https://rpc.ankr.com/eth']) == (
        "Returning a list of endpoints: ['https://[ETH_IP]/[ETH_PATH]']"
    )
    assert fmt(formatter, 'Initializing sgx wallet https://192.0.2.10:1026/base/') == (
        'Initializing sgx wallet https://[SGX_IP]:1026/[SGX_PATH]'
    )
    assert fmt(formatter, 'Max retries exceeded with url: /base/ (Caused by boom)') == (
        'Max retries exceeded with url: /[SGX_PATH] (Caused by boom)'
    )


def test_word_like_paths_are_kept_outside_urls():
    formatter = make_formatter(**WORD_PATHS, log_format=log.LOG_FORMAT)
    tm_eth = '/usr/src/tm/transaction_manager/eth.py'
    record = logging.LogRecord('tm', logging.INFO, tm_eth, 134, 'eth_chainId: base fee', (), None)
    assert formatter.format(record).endswith(' [eth:134] eth_chainId: base fee')
    for line in (
        f'File "{tm_eth}", line 134, in send',
        'File "/venv/site-packages/web3/eth/eth.py", line 297, in get_balance',
        'File "/venv/site-packages/web3/middleware/base.py", line 41, in wrapper',
        'insufficient eth balance, base fee too high',
        'other hosts: https://eth-mainnet.g.alchemy.com/v2/ https://eth.llamarpc.com/',
    ):
        assert fmt(formatter, line).endswith(f' {line}')


def test_longer_secret_is_hidden_whole():
    formatter = make_formatter(
        sgx_url='https://192.0.2.10:1026/?token=abc',
        eth_url='https://node.example/?token=abc&key=def',
    )
    assert fmt(formatter, 'https://node.example/?token=abc&key=def') == (
        'https://[ETH_IP]/?[ETH_QUERY]'
    )


def test_plain_urls_hide_only_hosts_and_key_names():
    st = SimpleNamespace(
        sgx_url=AnyUrl('https://192.0.2.10:1026'), endpoint=AnyUrl('http://127.0.0.1:8545')
    )
    with mock.patch.object(log, 'get_node_settings', return_value=st):
        patterns = log.compose_hiding_patterns()
    assert sorted(patterns.values()) == ['[ETH_IP]', '[SGX_IP]', '[SGX_KEY]']
    formatter = log.HidingFormatter('%(message)s', patterns)
    assert fmt(formatter, 'Key %s at %s', 'NEK:abc123', 'https://192.0.2.10:1026/') == (
        'Key [SGX_KEY] at https://[SGX_IP]:1026/'
    )
