"""run_r1.watch scenarios: a fake clock, a fake client (observer events appended per
tick, r1_reload answering reload.request) and stubbed profile generation. No server,
client or model is used."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from scripts import m1, run_r1

ROOT = Path(__file__).resolve().parents[1]
LOCK = 'prt_fild06'
CHANGER = run_r1.JOB_CHANGER


def sample(t, map=LOCK, base=12, job=5, job_id=0, x=50, y=50, dead=0):
    return {'t': t, 'type': 'sample', 'connected': 1, 'map': map, 'x': x, 'y': y, 'hp': 50, 'hp_max': 120,
            'dead': dead, 'sitting': 0, 'zeny': 500, 'ai': [], 'inventory': {'512': 2}, 'stats': {'str': 20},
            'equipped': [1201], 'job_id': job_id, 'points_skill': 0,
            'level': {'base': base, 'exp': 10, 'exp_max': 100, 'job': job, 'job_exp': 4, 'job_exp_max': 50}}


class Clock:
    def __init__(self, t=1000.0):
        self.now = t
        self.tick = None

    def time(self):
        return self.now

    def sleep(self, dt):
        self.now += dt
        if self.tick:
            self.tick(self.now)


class World:
    """One character's directory plus the fakes watch talks to."""
    def __init__(self, test, policy_level=12):
        self.temp = Path(tempfile.mkdtemp())
        test.addCleanup(__import__('shutil').rmtree, self.temp, True)
        self.runtime = self.temp/'runtime'
        run_r1.use('tarin')
        self.p = run_r1.paths(self.runtime)
        self.p['observer'].mkdir(parents=True)
        policy = json.loads((ROOT/'config/r1-policy.json').read_text(encoding='utf-8'))
        policy['character']['level']['base'] = policy_level
        self.p['effective'].write_text(json.dumps(policy))
        (self.p['base']/'processes.json').write_text(json.dumps({run_r1.CLIENT: {'pid': 4242, 'exe': 'x'}}))
        self.clock, self.alive, self.reload_lock = Clock(), True, None
        self.script = {}  # tick number -> events to append
        self.ticks, self.prepared, self.stopped, self.started = 0, [], 0, []
        self.resources = lambda pid, **kw: {'ram_available': 8 * 2**30, 'gpu_used_mib': 1000, 'client_ws': 2**20, 'cpu_s': None}
        self.prepare_error = None
        self.gear = None
        self.clock.tick = self.on_tick
        for target, value in {'time': self.clock, 'bind': lambda rt: None, 'alive': lambda pid: self.alive,
                              'resources': lambda pid, **kw: self.resources(pid, **kw), 'stop': self.stop,
                              'prepare': self.prepare, 'progress_report': lambda *a, **k: {},
                              'gear_buy': lambda *a: self.gear, 'FieldChoice': self.choice,
                              'social_controller': lambda rt, **kw: None}.items():  # R3 social: tests/test_r3_social.py
            patcher = mock.patch.object(run_r1, target, value)
            patcher.start()
            test.addCleanup(patcher.stop)
        patcher = mock.patch.object(m1, 'RUN', self.p['base'])
        patcher.start()
        test.addCleanup(patcher.stop)

    def choice(self, runtime, service=None):
        world = self

        class Choice:
            pending = None

            def start(self, policy, why, history=None, until=None):
                world.started.append(why)
                self.pending = {'why': why}

            def poll(self):
                if not self.pending:
                    return None
                why, self.pending = self.pending['why'], None
                return {'field_id': LOCK, 'trigger': why, 'decision': 'local_fallback', 'served_by': None}
        return Choice()

    def prepare(self, runtime, policy_path=None, character=None, goto=None):
        self.prepared.append({'policy_path': policy_path, 'goto': goto})
        if self.prepare_error:
            raise ValueError(self.prepare_error)
        return {'config': {'lockMap': goto[0] if goto else LOCK}, 'gear': None, 'kinds': {}}

    def stop(self, runtime):
        self.stopped += 1

    def emit(self, *events):
        with self.p['events'].open('a', encoding='utf-8') as f:
            for e in events:
                f.write(json.dumps(e) + '\n')

    def on_tick(self, now):
        self.ticks += 1
        request = self.p['observer']/'reload.request'
        if request.exists() and self.reload_lock is not False:  # r1_reload answers the request
            rid = request.read_text().strip()
            request.unlink()
            lock = self.reload_lock or self.prepared[-1].get('goto') and self.prepared[-1]['goto'][0] or LOCK
            self.emit({'t': now, 'type': 'reloaded', 'id': rid, 'ok': 1, 'error': '', 'lockMap': lock})
        events = self.script.get(self.ticks)
        self.emit(*(e(now) if callable(e) else e for e in (events or [lambda t: sample(t)])))

    def watch(self, seconds=60, policy_path=None):
        return run_r1.watch(self.runtime, seconds, policy_path, self.temp/'summary.json', 2**30, None)


class Watch(unittest.TestCase):
    def test_quiet_run_ends_on_budget_with_summary(self):
        w = World(self)
        out = w.watch(60)
        self.assertEqual(out['stop_reason'], 'time_budget')
        self.assertTrue((w.temp/'summary.json').exists())
        self.assertEqual((w.prepared, w.started, w.stopped), ([], [], 1))

    def test_profile_level_from_effective_policy_triggers_no_spurious_refit(self):
        w = World(self, policy_level=12)  # the sample's level: nothing to refit
        w.watch(30)
        self.assertEqual(w.started, [])
        w2 = World(self, policy_level=9)  # outgrown profile: refit at once
        w2.watch(30)
        self.assertEqual(w2.started, ['level_up'])

    def test_policy_path_reaches_every_refit(self):
        w = World(self, policy_level=9)
        policy = w.temp/'policy.json'
        policy.write_text((ROOT/'config/r1-policy.json').read_text(encoding='utf-8'))
        w.watch(30, policy)
        self.assertTrue(w.prepared)
        self.assertEqual({p['policy_path'] for p in w.prepared}, {policy})

    def test_death_marks_danger_and_asks_for_a_field(self):
        w = World(self)
        w.script[2] = [lambda t: {'t': t, 'type': 'died', 'map': LOCK, 'level': {'base': 12}}, lambda t: sample(t)]
        out = w.watch(40)
        self.assertEqual(json.loads(w.p['danger'].read_text())[LOCK]['deaths'], 1)
        self.assertEqual(w.started, ['death'])
        self.assertEqual(out['stop_reason'], 'time_budget')

    def test_three_deaths_in_the_window_stop_the_run(self):
        w = World(self)
        w.script[1] = [lambda t, i=i: {'t': t - i, 'type': 'died', 'map': LOCK} for i in range(3)]
        self.assertEqual(w.watch(60)['stop_reason'], 'death_loop')

    def test_job10_approach_after_a_death_on_the_field(self):
        """A death on the hunt field and Job 10 in the same tick: the approach goes on
        (the dangerous field is not hunted during it) and ends at the Job Changer."""
        w = World(self)
        w.script[1] = [lambda t: {'t': t, 'type': 'died', 'map': LOCK, 'level': {'base': 12}},
                       lambda t: sample(t, job=10)]
        w.script[3] = [lambda t: sample(t, map=CHANGER[0], x=CHANGER[1], y=CHANGER[2], job=10)]
        out = w.watch(120)
        self.assertEqual(out['stop_reason'], 'job10_ready')
        self.assertEqual(w.prepared[0]['goto'], CHANGER)

    def test_approach_profile_error_stops_cleanly(self):
        w = World(self)
        w.prepare_error = 'policy is for Nilo, not Tarin'
        w.script[1] = [lambda t: sample(t, job=10)]
        out = w.watch(60)
        self.assertEqual(out['stop_reason'], 'approach_error')
        self.assertEqual(w.stopped, 1)

    def test_reload_that_kept_the_old_config_is_detected(self):
        w = World(self, policy_level=9)
        w.reload_lock = 'prt_fild08'  # OpenKore reported ok but kept another lockMap
        self.assertEqual(w.watch(60)['stop_reason'], 'reload_not_applied')

    def test_unanswered_reload_stops_after_the_confirm_window(self):
        w = World(self, policy_level=9)
        w.reload_lock = False  # r1_reload never answers
        out = w.watch(run_r1.RELOAD_CONFIRM_S + 60)
        self.assertEqual(out['stop_reason'], 'reload_unconfirmed')

    def test_party_joining_and_leaving_the_field_refits_and_a_field_too_dangerous_alone_is_left(self):
        w = World(self)
        here = lambda t: dict(sample(t), party_here=3)
        w.script = {n: [here] for n in range(3, 9)}
        out = w.watch(run_r1.TEAM_HOLD_S * 3)
        team = [r.get('team') for r in out['refit_requests'] if r.get('trigger') == 'team']
        self.assertEqual((team, w.started), ([3, 0], []))       # the same field, with them and later without
        w = World(self)
        w.script = {n: [here] for n in range(3, 9)}

        def refuse(*a, **k):
            if w.ticks > 9:
                raise ValueError('hunt field is hostile')
            return World.prepare(w, *a, **k)
        with mock.patch.object(run_r1, 'prepare', refuse):
            w.watch(run_r1.TEAM_HOLD_S * 3)
        self.assertEqual(w.started[:1], ['party_left'])

    def test_a_hard_lesson_is_kept_and_changes_the_profile_once(self):
        w = World(self)
        hurt = lambda t: {'t': t, 'type': 'hurt', 'mob': 1019, 'damage': 280, 'skill': 169, 'who': 'me', 'hp_max': 100}
        w.script[2] = [hurt, lambda t: {'t': t + 1, 'type': 'died', 'map': 'other', 'level': {'base': 12}}, lambda t: sample(t)]
        out = w.watch(120)
        lesson = [r for r in out['refit_requests'] if r.get('trigger') == 'lesson']
        self.assertEqual([r['wary'] for r in lesson], [['Peco Peco']])
        self.assertEqual(json.loads(w.p['lessons'].read_text(encoding='utf-8'))['Peco Peco']['hit'], 280)

    def test_gear_refit_is_requested_once_for_the_same_plan(self):
        w = World(self)
        w.gear = 1116  # the plan keeps wanting the same purchase
        out = w.watch(run_r1.GEAR_REFIT_S * 4)
        gear = [r for r in out['refit_requests'] if r.get('trigger') == 'gear']
        self.assertEqual(len(gear), 1)
        self.assertEqual(gear[0]['buy'], 1116)

    def test_failure_inside_the_loop_still_stops_and_summarizes(self):
        w = World(self)

        def broken(pid, **kw):
            raise RuntimeError('nvidia-smi exploded')
        w.resources = broken
        out = w.watch(60)
        self.assertTrue(out['stop_reason'].startswith('error:RuntimeError'))
        self.assertEqual(w.stopped, 1)
        self.assertTrue((w.temp/'summary.json').exists())

    def test_unknown_gpu_reading_is_not_fatal(self):
        w = World(self)
        w.resources = lambda pid, **kw: {'ram_available': 8 * 2**30, 'gpu_used_mib': None, 'client_ws': 1, 'cpu_s': None}
        out = w.watch(30)
        self.assertEqual((out['stop_reason'], out['resources']['gpu_used_mib']), ('time_budget', None))

    def test_client_that_exits_by_itself_leaves_no_registry(self):
        w = World(self)
        w.alive = False
        out = w.watch(60)
        self.assertEqual((out['stop_reason'], w.stopped), ('client_exited', 0))
        self.assertFalse((w.p['base']/'processes.json').exists())

    def test_field_history_counts_from_the_last_decision_cut(self):
        w = World(self, policy_level=9)
        w.p['field'].write_text(json.dumps({'field_id': LOCK, 'history_until': 500}))
        w.emit({'t': 600, 'type': 'kill'})  # an earlier leg's tail, after the last decision
        seen = []
        real = run_r1.field_history
        with mock.patch.object(run_r1, 'field_history', lambda ev: seen.append(ev) or real(ev)):
            w.watch(20)
        self.assertTrue(any(e['t'] == 600 for e in seen[0]))


class Reading(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name)/'events.jsonl'

    def append(self, text):
        with self.path.open('a', encoding='utf-8') as f:
            f.write(text)

    def test_tail_reads_only_new_complete_lines_since_the_start(self):
        self.append(json.dumps({'t': 5, 'type': 'old'}) + '\n' + json.dumps({'t': 20, 'type': 'a'}) + '\n{"t": 21, "ty')
        tail = run_r1.EventTail(self.path, since=10)
        self.assertEqual([e['type'] for e in tail.poll()], ['a'])
        self.append('pe": "b"}\n')
        self.assertEqual([e['type'] for e in tail.poll()], ['a', 'b'])
        self.assertEqual(tail.poll(), run_r1.read_events(self.path, 10))

    def test_tail_follows_a_file_moved_aside(self):
        self.append(json.dumps({'t': 20, 'type': 'a'}) * 1 + '\n')
        tail = run_r1.EventTail(self.path, since=10)
        tail.poll()
        run_r1.rotate_events(self.path, limit=1)
        self.assertFalse(self.path.exists())
        self.assertEqual(len(list(Path(self.dir.name).glob('events-*.jsonl'))), 1)
        self.append(json.dumps({'t': 30, 'type': 'b'}) + '\n')
        self.assertEqual([e['type'] for e in tail.poll()], ['a', 'b'])

    def test_tail_keeps_only_a_window_and_absolute_positions(self):
        self.append(''.join(json.dumps({'t': t, 'type': 'died' if t == 50 else 'x'}) + '\n' for t in range(0, 101, 10)))
        tail = run_r1.EventTail(self.path, since=0, window_s=30)
        self.assertEqual([e['t'] for e in tail.poll()], [70, 80, 90, 100])  # bounded memory
        self.assertEqual((tail.total, tail.dropped, tail.start), (11, 7, 70))
        seen = tail.total
        self.append(json.dumps({'t': 110, 'type': 'died'}) + '\n')
        tail.poll()
        self.assertEqual([e['t'] for e in tail.after(seen)], [110])           # only what came after
        self.assertEqual(run_r1.read_events(self.path, 0)[5]['type'], 'died')  # the file keeps everything

    def test_small_file_is_not_rotated(self):
        self.append(json.dumps({'t': 1, 'type': 'a'}) + '\n')
        run_r1.rotate_events(self.path)
        self.assertTrue(self.path.exists())


class GpuCadence(unittest.TestCase):
    def test_gpu_is_read_once_a_minute_and_the_reading_is_kept(self):
        w = World(self)
        asked = []

        def res(pid, gpu=True):
            asked.append(gpu)
            return {'ram_available': 8 * 2**30, 'gpu_used_mib': 1000 if gpu else None, 'client_ws': 1, 'cpu_s': None}
        w.resources = res
        out = w.watch(180)
        self.assertEqual(sum(asked), 3)  # t=10, 70, 130 of 18 ticks
        self.assertEqual(out['resources']['gpu_used_mib'], [1000, 1000])

    def test_gpu_over_the_limit_keeps_playing_without_the_model(self):
        w = World(self)
        w.resources = lambda pid, gpu=True: {'ram_available': 8 * 2**30, 'gpu_used_mib': run_r1.GPU_MAX if gpu else None,
                                             'client_ws': 1, 'cpu_s': None}
        out = w.watch(60)
        self.assertEqual(out['stop_reason'], 'time_budget')   # never stopped for the GPU
        self.assertGreater(out['gpu_busy_s'], 0)


class Facts(unittest.TestCase):
    def test_nothing_worn_is_still_a_fact(self):
        self.assertEqual(run_r1.facts_of(dict(sample(1), equipped=[]))['equipped'], [])
        self.assertIsNone(run_r1.facts_of({k: v for k, v in sample(1).items() if k != 'equipped'}))

    def test_first_job_only_offers_classes_the_generator_knows(self):
        from scripts.build_r1_profile import JOB_SKILL_PREFIX
        self.assertLessEqual(set(run_r1.JOBS.values()), set(JOB_SKILL_PREFIX))
        with self.assertRaises(ValueError):
            run_r1.first_job(Path('unused'), 'Mage')


if __name__ == '__main__':
    unittest.main()


class Social(unittest.TestCase):
    def test_social_request_reaches_r1_act_and_the_summary(self):
        w = World(self)
        calls = []

        class Fake:
            plan_field = take_plan = staticmethod(lambda: None)
            together = staticmethod(lambda: 0)

            def step(self, events):
                calls.append(len(events))
                return {'id': 'greet-nilo-1', 'action': 'say', 'channel': 'public', 'text': 'Hi Nilo!'} \
                    if len(calls) == 3 else None
        with mock.patch.object(run_r1, 'social_controller', lambda rt, **kw: Fake()):
            out = w.watch(30)
        request = json.loads((w.p['observer']/'act.request').read_text(encoding='utf-8'))
        self.assertEqual(request['text'], 'Hi Nilo!')
        self.assertEqual([r['id'] for r in out['social_requests']], ['greet-nilo-1'])
        self.assertGreaterEqual(len(calls), 10)  # polled every 2 s, not every 10 s


class SharedPlan(unittest.TestCase):
    def test_agreed_field_is_applied_as_an_own_decision(self):
        w = World(self)
        plans = [{'field': 'prt_fild06', 'with': 'Tarin'}]

        class Fake:
            plan_field = staticmethod(lambda: None)
            together = staticmethod(lambda: 0)
            step = staticmethod(lambda events: None)
            take_plan = staticmethod(lambda: plans.pop() if plans else None)
        with mock.patch.object(run_r1, 'social_controller', lambda rt, **kw: Fake()):
            out = w.watch(30)
        field = json.loads(w.p['field'].read_text(encoding='utf-8'))
        self.assertEqual((field['field_id'], field['decision'], field['reason']),
                         ('prt_fild06', 'party_plan', 'agreed with Tarin'))
        plan = [r for r in out['refit_requests'] if r.get('trigger') == 'party_plan']
        self.assertEqual((len(plan), plan[0]['field'], plan[0]['agreed_with']), (1, 'prt_fild06', 'Tarin'))
        self.assertEqual(out['stop_reason'], 'time_budget')

    def test_level_up_decision_keeps_the_agreed_field(self):
        choice = run_r1.FieldChoice.__new__(run_r1.FieldChoice)
        choice.planner, choice.prefer = None, (lambda: 'prt_fild06')
        choice.runtime = None
        choice.pending = {'why': 'level_up', 'options': [{'field_id': 'prt_fild08', 'score': 3}, {'field_id': 'prt_fild06', 'score': 2}],
                          'current': 'prt_fild08', 'previous': 'prt_fild08', 'history': {}, 'history_until': 0, 'facts': {}}
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(run_r1, 'paths', lambda rt: {'field': Path(d)/'field.json', 'decisions': Path(d)/'d.jsonl'}):
            out = choice.poll()
        self.assertEqual((out['field_id'], out['decision']), ('prt_fild06', 'party_plan'))
        choice.pending = dict(out, why='level_up', options=[{'field_id': 'prt_fild08', 'score': 3}], current='prt_fild08',
                              previous='prt_fild06', history={}, history_until=0, facts={})
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(run_r1, 'paths', lambda rt: {'field': Path(d)/'field.json', 'decisions': Path(d)/'d.jsonl'}):
            out = choice.poll()   # no longer a validated option (e.g. a death there): decide alone
        self.assertEqual((out['field_id'], out['decision']), ('prt_fild08', 'local'))
