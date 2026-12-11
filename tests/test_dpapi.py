"""DPAPI 读写测试：用假密码加密再解密，密文里搜不到原文。"""

from __future__ import annotations

import pytest

from token_runway import dpapi
from token_runway.secrets_store import SecretsError, SecretsStore

pytestmark = pytest.mark.skipif(dpapi._crypt32 is None, reason="DPAPI 只在 Windows 上可用")

FAKE_PASSWORD = "jia-de-mi-ma-123"
FAKE_USER = "fake-user@example.com"


def test_protect_then_unprotect_round_trip():
    plain = f"{FAKE_USER}:{FAKE_PASSWORD}".encode("utf-8")
    cipher = dpapi.protect(plain)
    assert cipher != plain
    assert dpapi.unprotect(cipher) == plain


def test_ciphertext_does_not_contain_plaintext():
    cipher = dpapi.protect(f"{FAKE_USER}:{FAKE_PASSWORD}".encode("utf-8"))
    for needle in (FAKE_PASSWORD.encode("utf-8"), FAKE_USER.encode("utf-8"), "fake".encode("utf-8")):
        assert needle not in cipher


def test_same_plaintext_encrypts_differently():
    plain = b"same-input"
    assert dpapi.protect(plain) != dpapi.protect(plain)


def test_unprotect_rejects_garbage():
    with pytest.raises(dpapi.DpapiError):
        dpapi.unprotect(b"not-a-dpapi-blob")


def test_secrets_file_hides_credentials(tmp_path):
    path = tmp_path / "secrets.dpapi"
    store = SecretsStore(path)
    store.set_usage_desk_url("http://192.0.2.10:9000")
    store.set_credentials("b-ai", FAKE_USER, FAKE_PASSWORD)
    store.set_session("b-ai", {"cookies": [{"name": "sid", "value": "fake-cookie-value"}]})

    raw = path.read_bytes()
    for needle in (FAKE_PASSWORD, FAKE_USER, "fake-cookie-value", "192.0.2.10"):
        assert needle.encode("utf-8") not in raw

    reopened = SecretsStore(path)
    assert reopened.usage_desk_url() == "http://192.0.2.10:9000"
    assert reopened.credentials("b-ai") == {"username": FAKE_USER, "password": FAKE_PASSWORD}
    assert reopened.session("b-ai")["cookies"][0]["value"] == "fake-cookie-value"
    assert reopened.credentials("grok") is None


def test_forget_removes_credentials_and_session(tmp_path):
    store = SecretsStore(tmp_path / "secrets.dpapi")
    store.set_credentials("grok", FAKE_USER, FAKE_PASSWORD)
    store.set_session("grok", {"cookies": []})
    store.forget("grok")
    assert store.credentials("grok") is None
    assert store.session("grok") is None


def test_wrong_file_header_is_rejected(tmp_path):
    path = tmp_path / "secrets.dpapi"
    path.write_bytes(b"NOT-MAGIC" + b"whatever")
    with pytest.raises(SecretsError):
        SecretsStore(path).usage_desk_url()
