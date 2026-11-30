from transaction_manager import config
from transaction_manager.utils import config_string


def test_config_string_skips_private_key(monkeypatch):
    monkeypatch.setattr(config, 'ETH_PRIVATE_KEY', '0x' + 'ab' * 32)
    out = config_string(vars(config))
    assert 'ETH_PRIVATE_KEY' not in out
    assert 'abab' not in out
    assert f'GAS_MULTIPLIER: {config.GAS_MULTIPLIER}' in out
