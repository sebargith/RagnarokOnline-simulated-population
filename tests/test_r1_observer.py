import tempfile
import unittest
from pathlib import Path

from scripts import install_observer
from scripts.r1_panel import RealGame


class Install(unittest.TestCase):
    def test_render_fills_account(self):
        text = install_observer.render(2000020).decode('utf-8')
        self.assertNotIn('__OBSERVER_ACCOUNT__', text)
        self.assertIn('.observer = 2000020;', text)

    def test_stage_is_idempotent_and_refuses_other_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'npc/custom').mkdir(parents=True)
            (root/'npc/scripts_custom.conf').write_bytes(b'npc: npc/custom/a.txt\r\n')
            install_observer.stage(root, b'script')
            install_observer.stage(root, b'script')
            conf = (root/'npc/scripts_custom.conf').read_bytes()
            self.assertEqual(conf.count(install_observer.ENTRY), 1)
            self.assertTrue(conf.endswith(install_observer.ENTRY + b'\r\n'))
            with self.assertRaises(RuntimeError):
                install_observer.stage(root, b'other')


class Game(unittest.TestCase):
    def game(self, running=False):
        self.calls, self.launched, self.rows = [], [], ''
        def sql(statement):
            self.calls.append(statement)
            if statement.startswith('REPLACE'):
                self.rows = statement.split("'")[1]
            return self.rows + '\n'
        return RealGame(Path('.'), sql=sql, running=lambda: running, launch=lambda: self.launched.append(1))

    def test_follow_writes_target_and_launches_once(self):
        g = self.game()
        r = g.status('nilo', launch=True)
        self.assertEqual(r['target'], 'Nilo')
        self.assertTrue(r['launched'])
        self.assertIn("(2000020, 'Nilo')", self.calls[0])

    def test_running_client_is_not_relaunched(self):
        g = self.game(running=True)
        r = g.status('tarin', launch=True)
        self.assertNotIn('launched', r)
        self.assertEqual(self.launched, [])

    def test_unknown_bot_never_reaches_sql(self):
        g = self.game()
        r = g.status("x'); DROP TABLE login; --", launch=True)
        self.assertIn('error', r)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.launched, [])

    def test_autologin_launcher_used_only_when_present(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp)
            (runtime/'player-client').mkdir()
            g = RealGame(runtime, sql=lambda s: '', running=lambda: True, launch=lambda: None)
            self.assertEqual(g.client().name, 'Play-Local.cmd')
            self.assertFalse(g.status()['autologin'])
            (runtime/'player-client/Play-Observer.cmd').write_text('x')
            self.assertEqual(g.client().name, 'Play-Observer.cmd')
            self.assertTrue(g.status()['autologin'])

    def test_account_returns_only_login_fields(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp)
            (runtime/'player-client').mkdir()
            (runtime/'player-client/PLAYER_ACCOUNT.txt').write_text(
                'Local account\nUsername: u1\nPassword: p:w\nCharacter: Visitor\nServer: M1 Local\n', encoding='utf-8')
            g = RealGame(runtime, sql=lambda s: '', running=lambda: False, launch=lambda: None)
            self.assertEqual(g.account(), {'username': 'u1', 'password': 'p:w', 'character': 'Visitor'})


if __name__ == '__main__':
    unittest.main()
