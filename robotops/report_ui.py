"""Interface strings for newly rendered offline reports and terminal notices."""

import re
from contextvars import ContextVar
from functools import wraps

from . import preferences

_current = ContextVar("report_language", default=None)


def localized(render):
    """Use a consistent locale across a render, even if settings change mid-job."""

    @wraps(render)
    def wrapped(*args, **kwargs):
        token = _current.set(language())
        try:
            return render(*args, **kwargs)
        finally:
            _current.reset(token)

    return wrapped


def language():
    return _current.get() or preferences.load()["language"]


def text(english, korean):
    return korean if language() == "ko" else english


def template(source):
    """Select bilingual labels in a trusted template before inserting any data."""
    lang = language()
    return re.sub(
        r"⟦([^⟧‖]*)‖([^⟧]*)⟧",
        lambda match: match[2 if lang == "ko" else 1],
        source.replace('lang="en"', f'lang="{lang}"', 1),
    )
