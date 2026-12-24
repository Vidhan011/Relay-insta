import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from cryptography.fernet import Fernet
from relay import app as server, db, graph, snapshots


class CloudTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for module, name, value in [(db,'DATA',self.root),(db,'MEDIA',self.root/'media'),
                                     (snapshots,'DATA',self.root)]:
            self.enterContext(patch.object(module,name,value))
        self.enterContext(patch.dict(os.environ, {
            'RELAY_SEED_DEMO':'0','RELAY_META_OAUTH':'1','META_APP_ID':'123',
            'META_APP_SECRET':'test','META_CONFIG_ID':'123','META_GRAPH_VERSION':'v27.0',
            'META_REDIRECT_URI':'https://localhost/api/v1/integrations/instagram/callback',
            'META_TOKEN_KEY':Fernet.generate_key().decode(), 'RELAY_REQUIRE_AUTH':'1',
            'RELAY_ACCESS_PASSWORD':'test','RELAY_SESSION_KEY':'x'*40,
            'RELAY_SECURE_COOKIE':'1','META_LIVE_ENABLED':'0'}))
        self.client = server.create_app().test_client()
        self.client.post('/api/v1/session',json={'password':'test'},headers={'X-Relay-Action':'1'})

    def test_login(self):
        base='/api/v1/integrations/instagram/'
        for endpoint in ['browser','password']:
            self.assertEqual(self.client.post(base+endpoint,json={},headers={'X-Relay-Action':'1'}).status_code,404)
        auth=self.client.get(base+'authorize')
        self.assertEqual(urlsplit(auth.location).hostname,'www.facebook.com')
        state=parse_qs(urlsplit(auth.location).query)['state'][0]
        cb=base+'callback?state='+state+'&code=test'
        self.assertEqual(self.client.get(base+'callback?state=invalid').status_code,400)
        with patch.object(graph,'exchange_unified',return_value=[({'username':'example'},'1001',[graph.UNIFIED_SCOPE],b'test','2030-12-31')]):
            self.assertEqual(self.client.get(cb).status_code,302)
            self.assertEqual(self.client.get(cb).status_code,400)
        with db.db() as c:
            self.assertEqual(c.execute('select login_method from connections').fetchone()[0],'unified')
            self.assertEqual(c.execute('select count(*) from jobs').fetchone()[0],0)

    def test_snapshot(self):
        snapshots.snapshot()
        snapshots.snapshot()
        files=list((self.root/'snapshots').glob('*.sqlite'))
        self.assertEqual(len(files),1)
        with sqlite3.connect(files[0]) as c:
            self.assertEqual(c.execute('pragma integrity_check').fetchone()[0],'ok')
            self.assertEqual(c.execute('select count(*) from accounts').fetchone()[0],0)
        self.assertEqual(self.client.get('/api/v1/operations/status').json['snapshots'],1)
