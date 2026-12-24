import os
from unittest import TestCase
from unittest.mock import patch
from flask import Flask
from relay.viewer import register


class ViewerTests(TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ,{'RELAY_EMBEDDED_DISPLAY':'1',
            'META_REDIRECT_URI':'https://relay.example/callback'}))
        app=Flask(__name__)
        app.secret_key='fixture'
        register(app,'/api/v1')
        self.client=app.test_client()
        self.headers={'Host':'relay.example','Origin':'https://relay.example'}

    def login(self):
        with self.client.session_transaction(base_url='https://relay.example') as session:
            session['auth']=True

    def post(self,mode):
        return self.client.post('/api/v1/desktop',headers=self.headers,json={'mode':mode})

    def test_access(self):
        self.assertEqual(self.post('preview').status_code,403)
        self.login()
        self.assertEqual(self.post('other').status_code,400)
        self.assertNotEqual(self.post('preview').json['ticket'],self.post('signin').json['ticket'])
        self.headers['Origin']='https://foreign.example'
        self.assertEqual(self.post('signin').status_code,403)
        self.assertEqual(self.client.get('/api/v1/desktop/stream',headers=self.headers).status_code,403)
