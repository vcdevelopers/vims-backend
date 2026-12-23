"""Uploaded files are served through a signature instead of straight off disk.

Until now nginx served /media/ from the upload folders directly, so a vendor's
PAN card, cancelled cheque or registration form opened for anyone holding the
path -- and the paths were guessable (vendor_exports/sub_4_vrf.xlsx,
sub_5_vrf.xlsx, ...), so "holding the path" meant "able to count".

Every file URL now carries a signature over that file's own name. nginx hands
/media/ to Django, Django checks the signature and then returns an
X-Accel-Redirect so nginx still streams the bytes -- Django never reads the
file. A bare path gets 403, a signature from one file cannot open another, and
a link stops working once MEDIA_LINK_MAX_AGE has passed.

What this does NOT do: tie a link to the person who was given it. The app opens
documents with plain <a href target="_blank">, which carries no Authorization
header (the token lives in localStorage), and some pages are reached before
login, so demanding a token here would break both. Narrowing a link to one user
needs the frontend to fetch it at click time, and the frontend has no source.
"""
from __future__ import annotations

import posixpath
from urllib.parse import quote

from django.conf import settings
from django.core import signing
from django.core.files.storage import FileSystemStorage
from django.http import FileResponse, Http404, HttpResponse, HttpResponseForbidden

# Bump the salt to invalidate every link already handed out.
MEDIA_SIGNATURE_SALT = "vims.media.v1"

# The query parameter carrying the signature.
MEDIA_SIGNATURE_PARAM = "s"

# Where nginx is told to pick the file up. `internal`, so it is not a second
# unprotected route -- nginx refuses it unless Django asked for it.
INTERNAL_MEDIA_PREFIX = "/protected-media/"


def default_link_max_age() -> int:
    """Seconds a file URL stays valid."""
    return int(getattr(settings, "MEDIA_LINK_MAX_AGE", 7 * 24 * 60 * 60))


def sign_media_name(name: str) -> str:
    """A signature for this file and no other."""
    return signing.dumps(normalise_media_name(name), salt=MEDIA_SIGNATURE_SALT)


def unsign_media_name(token: str, max_age: int | None = None) -> str | None:
    """The file name the token was issued for, or None if it is no good."""
    if not token:
        return None
    try:
        name = signing.loads(
            token,
            salt=MEDIA_SIGNATURE_SALT,
            max_age=default_link_max_age() if max_age is None else max_age,
        )
    except signing.BadSignature:
        return None
    return name if isinstance(name, str) else None


def normalise_media_name(name: str) -> str:
    """One spelling per file, so signing and checking cannot disagree."""
    return (name or "").replace("\\", "/").strip("/")


def signed_media_url(name: str) -> str:
    """The public URL for a stored file, signature included."""
    base = settings.MEDIA_URL.rstrip("/") + "/" + quote(normalise_media_name(name))
    separator = "&" if "?" in base else "?"
    return f"{base}{separator}{MEDIA_SIGNATURE_PARAM}={sign_media_name(name)}"


class SignedMediaStorage(FileSystemStorage):
    """FileField.url now returns a signed URL.

    Overriding storage rather than the ~22 places that build a URL: every one
    of them ends up at .url, so this catches the ones I would have missed and
    any added later.
    """

    def url(self, name):
        return signed_media_url(name)


def _is_safe(path: str) -> bool:
    """Reject anything trying to climb out of the upload folders."""
    if not path or path.startswith("/"):
        return False
    normalised = posixpath.normpath(path)
    return not (normalised.startswith("..") or "/../" in f"/{normalised}/")


def serve_signed_media(request, path: str):
    """Serve an uploaded file, but only to a correctly signed request."""
    requested = normalise_media_name(path)

    if not _is_safe(requested):
        raise Http404("No such file.")

    signed_for = unsign_media_name(request.GET.get(MEDIA_SIGNATURE_PARAM, ""))

    if signed_for is None:
        return HttpResponseForbidden(
            "This file link is not valid. Open the document from AgileTrack to "
            "get a fresh link."
        )

    # A signature is for one file. Without this check any valid signature would
    # open anything, which is the hole this is here to close.
    if normalise_media_name(signed_for) != requested:
        return HttpResponseForbidden("This file link is not valid for this file.")

    if getattr(settings, "MEDIA_USE_X_ACCEL_REDIRECT", True):
        response = HttpResponse()
        # nginx fills in the body, type and length from the file itself.
        del response["Content-Type"]
        response["X-Accel-Redirect"] = INTERNAL_MEDIA_PREFIX + quote(requested)
        return response

    # Development, and anywhere nginx is not in front: serve it ourselves.
    from django.core.files.storage import default_storage

    if not default_storage.exists(requested):
        raise Http404("No such file.")
    return FileResponse(default_storage.open(requested, "rb"))
