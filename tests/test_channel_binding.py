import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from james import voice_bridge, voices, voice_io, model_transport, sources, selection, library
from james.core import Core
from james.store import Store


class Compatibility(unittest.TestCase):
    def test_channels(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            core = Core(Store(root/'local.sqlite'), dict(models=[]), '')
            core.publisher = None
            core.voices = voices.Voices(root/'voices.json', lambda: ['Room'])
            core.memory = library.Library(core.store, 1, '')
            bridge = voice_bridge.Bridge(core, '127.0.0.1')
            core.voices.bridge=bridge
            bridge.apply=lambda items: None
            sessions = []
            with patch.object(voice_bridge, 'pin', return_value='digest'):
                for serial in ('alpha', 'beta'):
                    core.voices.save(dict(action='save', id='', serial=serial, name=serial,
                        role='satellite', peer='fixture', port=9443, room='Room', enabled=True,volume=1))
                    key,row=bridge.resolve(serial, 'digest')
                    self.assertNotIn('uid',row)
                    session=bridge.session(key,row)
                    sessions.append(session)
                    self.assertIs(session.profile,core.profile)
                    self.assertIs(session.settings,core.settings)
                    self.assertIsNone(session.memory.account)
                    self.assertFalse((session.store.path.parent/'personality').exists())
                    self.assertEqual(session.store.satellite(key)['room'],'Room')
                self.assertNotEqual(sessions[0].store.path,sessions[1].store.path)
                with self.assertRaises(PermissionError):
                    bridge.resolve('alpha','wrong')
                grant=selection.SatelliteAccess(bridge,key,row)
                self.assertEqual(grant.level(),'control')
                src=sources.Sources(root/'sources.json')
                src.servers['demo']=cfg=dict(shared=False)
                self.assertFalse(src.permitted(cfg,grant))
                row['enabled']=False
                self.assertEqual(grant.level(),'none')
                row.update(enabled=True,uid=4)
                with patch.object(voice_bridge,'accounts_allowed',return_value={}):
                    self.assertEqual(grant.level(),'none')
                    with self.assertRaises(PermissionError):
                        bridge.resolve(serial,'digest')

    def test_pinned_channel(self):
        address='ssh+http://127.0.0.1:9931'
        with patch.object(model_transport,'LINK',address), patch.object(model_transport,'MODEL_HOST','127.0.0.1'), patch.object(model_transport,'TARGET',address+'/v1/chat/completions'):
            conn=model_transport.LocalTarget(address).connect()
            self.assertIsInstance(conn,model_transport.ModelLink)
            with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,CREDENTIALS_DIRECTORY=tmp):
                with self.assertRaises(OSError):
                    conn.connect()
            with self.assertRaises(ValueError):
                model_transport.LocalTarget(address+'0')
            with self.assertRaises(ValueError):
                model_transport.LocalTarget(address,'ollama')

    def test_tls_binding(self):
        url='https://speech.invalid:9443'
        with patch.dict(os.environ,JAMES_TTS_CREDENTIAL_ENDPOINT=url,CREDENTIALS_DIRECTORY='/run/example'), patch.object(voice_io.ssl,'create_default_context') as ctx:
            voice_io.speech_context(dict(url=url,tls={}))
            ctx.return_value.load_cert_chain.assert_called_once()
            ctx.return_value.reset_mock()
            voice_io.speech_context(dict(url=url+'0',tls={}))
            ctx.return_value.load_cert_chain.assert_not_called()
