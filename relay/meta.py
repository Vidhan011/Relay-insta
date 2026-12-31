"""Compatibility boundary for verified Browserless connections."""
import os

BROWSER_LOGIN_METHOD = "browserless"
LEGACY_MESSAGE = "Verify the Browserless profile in Accounts."


class ProviderError(Exception):
    """Instagram rejected the request, or the outcome is unknown.

    uncertain=True means the request was sent and the outcome is not
    confirmable from the response; such items are quarantined and never
    auto-retried.
    """
    def __init__(self, message, transient=False, uncertain=False, diagnostics=None):
        super().__init__(message)
        self.transient = transient
        self.uncertain = uncertain
        self.diagnostics = diagnostics or {}


class BeforePublish(ProviderError):
    """Local browser state confirms that Share could not have been invoked."""
    def __init__(self, message, stage, transient=False):
        super().__init__("Failed before publishing. " + message, transient=transient)
        self.stage = stage


class BrowserInterrupted(ProviderError):
    def __init__(self, message="Browserless session interrupted. Check the browser session limit and connection."):
        super().__init__(message, uncertain=True, diagnostics={"code": "browser_interrupted"})


class BrowserCapacity(ProviderError):
    def __init__(self):
        super().__init__("Browserless reached its session or usage limit. Wait before retrying or check the plan quota.",
                         transient=True)


def cipher():
    from cryptography.fernet import Fernet
    try:
        return Fernet(os.environ["META_TOKEN_KEY"].encode())
    except KeyError:
        raise ProviderError("Set META_TOKEN_KEY (a Fernet key) in the server environment first.") from None
    except Exception:
        raise ProviderError("META_TOKEN_KEY is not a valid Fernet key.") from None


def configured():
    try:
        cipher()
    except ProviderError:
        return False
    return bool(os.getenv("BROWSERLESS_TOKEN", "").strip())


def browser(connection):
    return bool(connection and connection.get("login_method") == BROWSER_LOGIN_METHOD
                and connection.get("cloud_id") and connection.get("cloud_name"))


def _ops(connection):
    if not browser(connection):
        raise ProviderError(LEGACY_MESSAGE)
    from .igbrowser import ops
    return ops


def list_media(account, connection, limit=12):
    return _ops(connection).list_media(account, connection, limit)


def create_media(account, connection, path, caption, *, alt_text="", ai_generated=False):
    return _ops(connection).create_media(account, connection, path, caption, alt_text=alt_text, ai_generated=ai_generated)


def verify(media_id, account, connection):
    return _ops(connection).verify(media_id, account, connection)


def media_info_by_url(account, connection, url):
    return _ops(connection).media_info_by_url(account, connection, url)


def list_comments(media_id, connection, limit=50, account=None):
    return _ops(connection).list_comments(media_id, connection, limit, account)


def reply_comment(media_id, comment_id, message, connection, account=None):
    return _ops(connection).reply_comment(media_id, comment_id, message, connection, account)


def create_comment(media_id, message, connection, account=None):
    return _ops(connection).create_comment(media_id, message, connection, account)
