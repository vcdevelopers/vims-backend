"""Uploaded files must not open for anyone holding (or guessing) the path.

Before this, nginx served /media/ from the upload folders, so
vendor_exports/sub_4_vrf.xlsx -- a vendor's registration form, bank details
included -- opened for anyone, and the numbering made the whole set walkable.
"""
import pytest
from django.core import signing
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.test import Client

from apps.core.media import (
    MEDIA_SIGNATURE_PARAM,
    SignedMediaStorage,
    normalise_media_name,
    sign_media_name,
    signed_media_url,
    unsign_media_name,
)

NAME = "vendor_exports/sub_4_vrf.xlsx"
OTHER = "vendor_attachments/sub_22/M_W_Events_Pvt_Ltd_Pan_Card.pdf"


def media_url(name, **params):
    from urllib.parse import urlencode
    url = "/media/" + name
    return f"{url}?{urlencode(params)}" if params else url


class TestTheSignature:
    def test_a_name_round_trips(self):
        assert unsign_media_name(sign_media_name(NAME)) == NAME

    def test_an_empty_token_is_refused(self):
        assert unsign_media_name("") is None

    def test_a_made_up_token_is_refused(self):
        assert unsign_media_name("not-a-real-token") is None

    def test_a_tampered_token_is_refused(self):
        token = sign_media_name(NAME)
        assert unsign_media_name(token[:-3] + "aaa") is None

    def test_a_token_expires(self):
        assert unsign_media_name(sign_media_name(NAME), max_age=-1) is None

    def test_a_token_from_another_salt_is_refused(self):
        foreign = signing.dumps(NAME, salt="some.other.salt")
        assert unsign_media_name(foreign) is None

    def test_the_name_is_normalised_so_spellings_cannot_disagree(self):
        assert normalise_media_name("/a/b.pdf") == "a/b.pdf"
        assert normalise_media_name("a\\b.pdf") == "a/b.pdf"
        assert normalise_media_name("") == ""


class TestTheStorageSignsEveryUrl:
    def test_storage_url_carries_a_signature(self):
        url = SignedMediaStorage().url(NAME)
        assert url.startswith("/media/")
        assert f"{MEDIA_SIGNATURE_PARAM}=" in url

    def test_the_signature_is_for_that_file(self):
        url = SignedMediaStorage().url(NAME)
        token = url.split(f"{MEDIA_SIGNATURE_PARAM}=")[1]
        assert unsign_media_name(token) == NAME

    def test_a_name_with_spaces_is_escaped(self):
        url = signed_media_url("vendor_attachments/MW  Udyam Cert.pdf")
        assert " " not in url.split("?")[0]

    def test_the_configured_storage_is_the_signing_one(self):
        assert isinstance(default_storage, SignedMediaStorage), (
            "settings.STORAGES['default'] must be SignedMediaStorage, or file "
            "URLs go out unsigned again"
        )


@pytest.mark.django_db
class TestServingTheFile:
    @pytest.fixture(autouse=True)
    def _nginx_in_front(self, settings):
        settings.MEDIA_USE_X_ACCEL_REDIRECT = True

    def test_a_bare_path_is_refused(self):
        assert Client().get(media_url(NAME)).status_code == 403

    def test_a_wrong_signature_is_refused(self):
        r = Client().get(media_url(NAME, **{MEDIA_SIGNATURE_PARAM: "rubbish"}))
        assert r.status_code == 403

    def test_a_signature_for_one_file_cannot_open_another(self):
        """The hole this would leave: one valid link opening everything."""
        token = sign_media_name(OTHER)
        r = Client().get(media_url(NAME, **{MEDIA_SIGNATURE_PARAM: token}))
        assert r.status_code == 403

    def test_an_expired_link_is_refused(self, settings):
        token = sign_media_name(NAME)
        settings.MEDIA_LINK_MAX_AGE = -1
        r = Client().get(media_url(NAME, **{MEDIA_SIGNATURE_PARAM: token}))
        assert r.status_code == 403

    def test_a_correct_link_is_handed_to_nginx(self):
        token = sign_media_name(NAME)
        r = Client().get(media_url(NAME, **{MEDIA_SIGNATURE_PARAM: token}))
        assert r.status_code == 200
        assert r["X-Accel-Redirect"] == "/protected-media/" + NAME

    def test_django_does_not_read_the_file_itself(self):
        """X-Accel-Redirect means nginx streams it; the body stays empty."""
        token = sign_media_name(NAME)
        r = Client().get(media_url(NAME, **{MEDIA_SIGNATURE_PARAM: token}))
        assert r.content == b""

    def test_a_path_climbing_out_is_refused(self):
        for bad in ["../.env", "a/../../.env", "vendor_exports/../../.env"]:
            token = sign_media_name(bad)
            r = Client().get(media_url(bad, **{MEDIA_SIGNATURE_PARAM: token}))
            assert r.status_code in (403, 404), bad

    def test_the_internal_prefix_is_escaped(self):
        name = "vendor_attachments/MW  Udyam Cert.pdf"
        token = sign_media_name(name)
        r = Client().get(media_url(name, **{MEDIA_SIGNATURE_PARAM: token}))
        assert r.status_code == 200
        assert " " not in r["X-Accel-Redirect"]


@pytest.mark.django_db
class TestWithoutNginx:
    @pytest.fixture(autouse=True)
    def _no_nginx(self, settings):
        settings.MEDIA_USE_X_ACCEL_REDIRECT = False

    def test_a_correct_link_serves_the_bytes(self, tmp_path, settings):
        settings.MEDIA_ROOT = tmp_path
        default_storage.save("probe.txt", ContentFile(b"hello"))
        token = sign_media_name("probe.txt")
        r = Client().get(media_url("probe.txt", **{MEDIA_SIGNATURE_PARAM: token}))
        assert r.status_code == 200
        assert b"".join(r.streaming_content) == b"hello"

    def test_a_missing_file_is_404_not_a_crash(self, tmp_path, settings):
        settings.MEDIA_ROOT = tmp_path
        token = sign_media_name("gone.txt")
        r = Client().get(media_url("gone.txt", **{MEDIA_SIGNATURE_PARAM: token}))
        assert r.status_code == 404

    def test_a_bare_path_is_still_refused(self):
        assert Client().get(media_url("probe.txt")).status_code == 403
