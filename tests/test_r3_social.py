"""R3 S2 social controller (agent/social.py): one templated greeting per peer, no loops."""
import json
import tempfile
import unittest
from pathlib import Path

from agent.social import GREET_COOLDOWN_S, MAX_PER_HOUR, RETRY_S, STALE_S, SocialController, write_request


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def seen(name, t, event='appear'):
    return {'type': 'seen', 'event': event, 'name': name, 't': t}


class Greeting(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = Clock()
        self.c = self.controller()

    def tearDown(self):
        self.tmp.cleanup()

    def controller(self):
        return SocialController('Tarin', ['Tarin', 'Nilo'], Path(self.tmp.name)/'social.json',
                                ignore=['Visitor'], clock=self.clock)

    def done(self, request, ok=True):
        return {'type': 'act_done' if ok else 'act_failed', 'id': request['id'], 't': self.clock.t}

    def test_greets_a_peer_once_with_the_template(self):
        r = self.c.step([seen('Nilo', self.clock.t)])
        self.assertEqual((r['action'], r['channel'], r['text'], r['near']), ('say', 'public', 'Hi Nilo!', 'Nilo'))
        self.assertIsNone(self.c.step([seen('Nilo', self.clock.t)]))          # in flight
        self.clock.t += 5
        self.assertIsNone(self.c.step([self.done(r), seen('Nilo', self.clock.t)]))  # cooldown

    def test_not_to_a_peer_that_already_left(self):
        self.assertIsNone(self.c.step([seen('Nilo', self.clock.t), seen('Nilo', self.clock.t, 'leave')]))
        self.assertIsNone(self.c.step([seen('Nilo', self.clock.t), {'type': 'map', 't': self.clock.t}]))

    def test_never_answers_chat_so_no_loop(self):
        events = [{'type': 'chat', 'channel': 'public', 'speaker': 'Nilo', 'text': 'Hi Tarin!', 't': self.clock.t}]
        self.assertIsNone(self.c.step(events))

    def test_ignores_humans_observer_self_and_stale_sightings(self):
        for name in ('Visitor', 'SomeHuman', 'Tarin'):
            self.assertIsNone(self.c.step([seen(name, self.clock.t)]), name)
        self.assertIsNone(self.c.step([seen('Nilo', self.clock.t - STALE_S - 1)]))

    def test_not_while_dead_or_low_hp(self):
        low = {'type': 'sample', 'connected': True, 'hp': 40, 'hp_max': 100, 'dead': 0, 't': self.clock.t}
        self.assertIsNone(self.c.step([low, seen('Nilo', self.clock.t)]))

    def test_failed_send_retries_on_next_sighting_and_cooldown_survives_restart(self):
        r = self.c.step([seen('Nilo', self.clock.t)])
        self.clock.t += 2
        self.assertIsNone(self.c.step([self.done(r, ok=False)]))   # too far: wait RETRY_S
        self.clock.t += RETRY_S
        r = self.c.step([])                                          # still in view: retried
        self.assertIsNotNone(r)
        self.clock.t += 2
        self.c.step([self.done(r)])
        self.clock.t += GREET_COOLDOWN_S - 10
        self.assertIsNone(self.controller().step([seen('Nilo', self.clock.t)]))   # restarted, still cooling
        self.clock.t += 20
        self.assertIsNotNone(self.controller().step([seen('Nilo', self.clock.t)]))

    def test_retries_stop_when_the_peer_leaves_or_after_the_window(self):
        r = self.c.step([seen('Nilo', self.clock.t)])
        self.clock.t += RETRY_S
        self.assertIsNone(self.c.step([self.done(r, ok=False), seen('Nilo', self.clock.t, 'leave')]))
        self.clock.t += RETRY_S
        self.assertIsNone(self.c.step([]))
        c = self.controller()
        r = c.step([seen('Nilo', self.clock.t)])
        self.clock.t += STALE_S + 1
        self.assertIsNone(c.step([self.done(r, ok=False)]))

    def test_hourly_cap(self):
        state = {'greeted': {}, 'sent': [self.clock.t - 10] * MAX_PER_HOUR}
        (Path(self.tmp.name)/'social.json').write_text(json.dumps(state), encoding='utf-8')
        self.assertIsNone(self.controller().step([seen('Nilo', self.clock.t)]))

    def test_request_is_written_atomically(self):
        write_request(self.tmp.name, {'id': 'x', 'action': 'say'})
        self.assertEqual(json.loads((Path(self.tmp.name)/'act.request').read_text(encoding='utf-8'))['id'], 'x')
        self.assertFalse((Path(self.tmp.name)/'act.writing').exists())


if __name__ == '__main__':
    unittest.main()
