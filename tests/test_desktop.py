import os
import tempfile
import unittest
import json
from pathlib import Path
from unittest.mock import patch

from scripts.relay_desktop import command
from relay import db, desktop


class DesktopTests(unittest.TestCase):
    def test_only_loopback_forwarding(self):
        invocation = command(16200,True)
        self.assertIn('127.0.0.1:16200:127.0.0.1:6080', invocation)
        self.assertNotIn('-g',invocation)
        self.assertIn('--check',invocation[-1])
        self.assertNotIn('--check',command(16200,False)[-1])

    def test_vnc_ignores_lock_keys(self):
        # noVNC already sends case-shifted keysyms; a forwarded Caps_Lock would invert them.
        calls=[]
        def popen(args,**_):
            calls.append(args)
            raise RuntimeError('stop')
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{'DISPLAY':':99'}), \
                patch.object(desktop.subprocess,'Popen',side_effect=popen):
            with self.assertRaises(RuntimeError):
                desktop.display(Path(tmp),False,True)
        self.assertEqual(calls[0][0],'x11vnc')
        self.assertIn('-skip_lockkeys',calls[0])

    def test_profile_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            home=base/'temp'
            (home/'profile').mkdir(parents=True)
            (home/'profile'/'Cookies').write_text('new')
            (home/'identity.json').write_text(json.dumps(dict(user_id='1001',username='example')))
            self.enterContext(patch.dict(os.environ,{'RELAY_BROWSER_PROFILES':str(base/'profiles')}))
            with patch.object(db,'DATA',base), patch.object(db,'MEDIA',base/'media'):
                db.migrate()
                from relay.igbrowser.profile import profile_dir
                target=profile_dir('1001')
                target.mkdir()
                (target/'Cookies').write_text('previous')
                with patch('relay.studio.tokens.connect_browser',side_effect=ValueError):
                    with self.assertRaises(ValueError):
                        desktop.save(home)
                self.assertEqual((target/'Cookies').read_text(),'previous')
