import time
from types import SimpleNamespace

import jwt
import pytest
from fastapi import HTTPException

from atguigu.app.services.auth import get_authorized_user
from atguigu.app.services import auth

TEST_SECRET = 'local-unit-test-secret-with-more-than-thirty-two-characters'


@pytest.fixture(autouse=True)
def test_auth_settings(monkeypatch):
    monkeypatch.setattr(auth, 'get_settings', lambda: SimpleNamespace(jwt_secret=TEST_SECRET, jwt_algorithm='HS256'))


def token(role):
    return jwt.encode({'user_id': 'test', 'role': role, 'exp': int(time.time()) + 60}, TEST_SECRET, algorithm='HS256')


def test_staff_accessing_admin_api_gets_forbidden():
    with pytest.raises(HTTPException) as error:
        get_authorized_user('Bearer ' + token('staff'), 'admin')
    assert error.value.status_code == 403


@pytest.mark.parametrize('value', ['not-a-token', token('unknown-role')], ids=['malformed', 'invalid-role'])
def test_invalid_token_gets_unauthorized(value):
    with pytest.raises(HTTPException) as error:
        get_authorized_user('Bearer ' + value, 'admin')
    assert error.value.status_code == 401
