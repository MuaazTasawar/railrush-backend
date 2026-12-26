"""Sign-out everywhere, password changes, and the limits on the admin's sign-in form."""

import pytest
from django.urls import reverse

from .models import User
from .test_auth import GOOD_PW, LOGIN, ME, REFRESH, WRONG_PW, bearer, error_code, make_user, tokens_for

pytestmark = pytest.mark.django_db

LOGOUT_ALL = "/api/auth/logout-all/"
PASSWORD = "/api/users/me/password/"
NEW_PW = "Marble-Falcon-Orchid-93"


def login(api, pw=GOOD_PW):
    return api.post(LOGIN, {"email": "rider@example.com", "password": pw}, format="json")


def refresh(api, token):
    return api.post(REFRESH, {"refresh": token}, format="json").status_code


def change(api, access, current, new):
    body = {"current_password": current, "new_password": new}
    return api.post(PASSWORD, body, format="json", **bearer(access))


def test_logout_all_ends_every_session(api):
    make_user()
    phone, laptop = login(api).json(), login(api).json()
    assert api.post(LOGOUT_ALL, **bearer(phone["access"])).status_code == 204
    assert [refresh(api, phone["refresh"]), refresh(api, laptop["refresh"])] == [401, 401]
    assert api.get(ME, **bearer(laptop["access"])).status_code == 401
    # Signing in again works.
    assert refresh(api, login(api).json()["refresh"]) == 200


def test_an_old_session_cannot_sign_the_new_one_out(api):
    make_user()
    old = login(api).json()["access"]
    api.post(LOGOUT_ALL, **bearer(old))
    current = login(api).json()["refresh"]
    assert api.post(LOGOUT_ALL, **bearer(old)).status_code == 401
    assert refresh(api, current) == 200


def test_tokens_from_before_session_versions_still_work(api):
    _, old_refresh = tokens_for(make_user())  # has no session claim
    assert refresh(api, old_refresh) == 200


def test_logout_all_needs_sign_in(api):
    assert api.post(LOGOUT_ALL).status_code == 401


def test_password_change_signs_out_other_devices(api):
    make_user()
    other, mine = login(api).json(), login(api).json()
    response = change(api, mine["access"], GOOD_PW, NEW_PW)
    assert response.status_code == 200
    assert refresh(api, other["refresh"]) == 401
    assert refresh(api, response.json()["refresh"]) == 200
    assert login(api).status_code == 401
    assert login(api, NEW_PW).status_code == 200


def test_password_change_checks_the_current_and_the_new_password(api):
    make_user()
    access = login(api).json()["access"]
    wrong = change(api, access, WRONG_PW, NEW_PW)
    weak = change(api, access, GOOD_PW, "password")
    assert (wrong.status_code, weak.status_code) == (400, 400)
    assert "current_password" in wrong.json()["error"]["details"]
    assert "new_password" in weak.json()["error"]["details"]
    assert login(api).status_code == 200


def test_password_change_is_throttled(api):
    make_user()
    access = login(api).json()["access"]
    codes = [change(api, access, WRONG_PW, NEW_PW).status_code for _ in range(6)]
    assert codes == [400] * 5 + [429]


def test_a_password_set_by_staff_signs_the_user_out(api, client):
    user = make_user()
    session = login(api).json()["refresh"]
    client.force_login(User.objects.create_superuser(email="staff@example.com"))
    url = reverse("admin:auth_user_password_change", args=[user.pk])
    response = client.post(url, {"password1": NEW_PW, "password2": NEW_PW, "usable_password": "true"})
    assert response.status_code == 302
    assert refresh(api, session) == 401
    assert login(api, NEW_PW).status_code == 200


def test_admin_sign_in_is_limited_per_account(client):
    User.objects.create_superuser(email="staff@example.com", password=GOOD_PW)
    url = reverse("admin:login")

    def attempt(pw, ip):
        body = {"username": "staff@example.com", "password": pw}
        return client.post(url, body, REMOTE_ADDR=ip).status_code

    assert [attempt(WRONG_PW, f"10.0.0.{i}") for i in range(5)] == [200] * 5
    assert attempt(GOOD_PW, "10.0.0.99") == 429
    assert client.get(url).status_code == 200


def test_admin_sign_in_still_works(client):
    User.objects.create_superuser(email="staff@example.com", password=GOOD_PW)
    body = {"username": "staff@example.com", "password": GOOD_PW, "next": "/admin/"}
    assert client.post(reverse("admin:login"), body).status_code == 302


def test_logout_error_uses_the_envelope(api):
    assert error_code(api.post(LOGOUT_ALL)) == "not_authenticated"
