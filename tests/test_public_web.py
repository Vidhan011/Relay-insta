import socket
import unittest
from unittest.mock import patch

from relay.public_web import destination, public_url, gateway


class PublicWebTests(unittest.TestCase):
    def test_navigation_and_redirect_policy(self):
        self.assertTrue(public_url('https://www.wikipedia.org/'))
        for url in ('http://example.com/', 'file:///etc/hosts', 'https://localhost/',
                    'https://127.0.0.1/', 'https://[::1]/','https://user@www.example.com/',
                    'https://relay.railway.internal/', 'https://example.org:9000/',
                    'https://metadata.google.internal/', 'https://example.com\\@host.org'):
            with self.subTest(url=url):
                self.assertFalse(public_url(url))

    def test_reject_private_or_mixed_results(self):
        with patch('socket.getaddrinfo') as lookup:
            for ip in ('10.0.0.1','127.0.0.1','192.168.1.1','100.64.0.1','169.254.169.254',
                       '224.0.0.1','0.0.0.0','172.16.0.1'):
                lookup.return_value=[(2,1,6,'',(answer,443)) for answer in ('93.184.216.34',ip)]
                with self.assertRaises(PermissionError):
                    destination('example.org')
            lookup.return_value=[(2,1,6,'',('93.184.216.34',443))]
            self.assertEqual(destination('example.org'),'93.184.216.34')
            lookup.assert_called_with('example.org.',443,socket.AF_INET,socket.SOCK_STREAM)

    def test_gateway_protects_every_connection(self):
        with gateway() as server:
            for target in ('127.0.0.1:443','example.org:80','localhost:443','relay.railway.internal:443'):
                with socket.create_connection(server.server_address,timeout=2) as client:
                    client.sendall(f'CONNECT {target} HTTP/1.1\r\n\r\n'.encode())
                    self.assertIn(b'403 Forbidden',client.recv(512))
