"""Instagram connection safety: legacy Meta OAuth rows, 2FA passthrough. instagrapi is mocked."""
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

from relay import db as store, meta
from relay.studio import engagement, tokens
from tests import test_studio


class InstagramConnectTests(unittest.TestCase):
    setUp = test_studio.StudioTests.setUp

    def account(self, login_method):
        with store.db(True) as c:
            c.execute("""INSERT INTO accounts(id,environment,handle,name,market,category,language,followers,reach,fee,status,kind,external_id)
                         VALUES ('ig-old','live','oldacct','oldacct','x','x','x',0,0,0,'Ready','Professional','42')""")
            c.execute("INSERT INTO connections(account_id,token,scopes,expires,login_method) VALUES (?,?,?,?,?)",
                      ("ig-old", meta.cipher().encrypt(b"IGAA-oauth-token"), "[]", "9999-12-31T23:59:59+00:00", login_method))
            return store.one(c, "SELECT * FROM accounts WHERE id='ig-old'"), store.one(c, "SELECT * FROM connections WHERE account_id='ig-old'")

    def fake_instagrapi(self):
        client = MagicMock()
        client.user_id = "42"
        client.get_settings.return_value = {"uuids": {}}
        module = types.SimpleNamespace(Client=MagicMock(return_value=client))
        return patch.dict(sys.modules, {"instagrapi": module}), client

    def test_legacy_oauth_connection_never_reaches_instagram(self):
        account, conn = self.account("unified")
        patcher, client = self.fake_instagrapi()
        with patcher:
            with self.assertRaises(meta.ProviderError) as raised:
                meta.client(account, conn)
        self.assertIn("Reconnect", str(raised.exception))
        client.login.assert_not_called()  # the OAuth token is never sent as a password
        with store.db() as c:
            self.assertEqual(engagement.comment_issue(c, account), meta.LEGACY_MESSAGE)

    def test_password_connection_logs_in(self):
        account, conn = self.account("instagram")
        patcher, client = self.fake_instagrapi()
        with patcher:
            meta.client(account, conn)
        client.login.assert_called_once_with("oldacct", "IGAA-oauth-token")

    def test_two_factor_code_reaches_instagram_and_reconnect_clears_legacy(self):
        self.account("unified")
        patcher, client = self.fake_instagrapi()
        with patcher:
            aid = tokens.connect_password("oldacct", "pw", "123456")
        self.assertEqual(aid, "ig-old")
        client.login.assert_called_once_with("oldacct", "pw", verification_code="123456")
        with store.db() as c:
            conn = store.one(c, "SELECT * FROM connections WHERE account_id='ig-old'")
        self.assertFalse(meta.legacy(conn))
        self.assertIsNone(conn["refresh_error"])


if __name__ == "__main__":
    unittest.main()
