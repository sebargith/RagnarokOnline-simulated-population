"""R1 OpenKore plugins: they compile against the pinned OpenKore, write valid UTF-8
JSON events, and keep the contract the supervisor reads (scripts/run_r1.py)."""
import json
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
OPENKORE = ROOT.parent/'vendor/openkore'
PERL = ROOT.parent/'vendor/strawberry-perl/perl/bin/perl.exe'
PLUGINS = sorted((ROOT/'bridge/r1').glob('*.pl')) + [ROOT/'bridge/openkore/m1_bridge.pl']


def perl():
    found = str(PERL) if PERL.exists() else shutil.which('perl')
    if not found or not (OPENKORE/'src/Plugins.pm').exists():
        raise unittest.SkipTest('Perl or the pinned OpenKore unavailable')
    return found


def text(name):
    return (ROOT/'bridge/r1'/name).read_text(encoding='utf-8')


class Compile(unittest.TestCase):
    def test_every_plugin_compiles_against_pinned_openkore(self):
        exe = perl()
        env = dict(os.environ, R1_OBSERVER_DIR=str(ROOT))
        for path in PLUGINS:
            with self.subTest(plugin=path.name):
                r = subprocess.run([exe, f'-I{OPENKORE/"src"}', f'-I{OPENKORE/"src/deps"}', f'-I{ROOT/"bridge/lib"}',
                                    '-c', str(path)], capture_output=True, text=True, timeout=60, env=env)
                self.assertEqual(r.returncode, 0, r.stderr[-2000:])


LIVE_ROUTE_CHECK = r"""
BEGIN { package Plugins; sub register {} sub addHooks { 1 } sub delHooks {} $INC{'Plugins.pm'} = 1; }
do $ENV{R1_LIVE} or die "load: $@ $!";
package Task::Route; our @ISA = ('Task');
package Task::MapRoute; our @ISA = ('Task');
package main;
my $route = bless {solution => [{x => 1, y => 2}, {x => 3, y => 4}], dest => {pos => {x => 5, y => 6}}}, 'Task::Route';
my $map_route = bless {ST_subtask => $route}, 'Task::MapRoute';
@Globals::ai_seq = ('mapRoute', 'attack');
@Globals::ai_seq_args = ($map_route, {ID => ""});
my $got = R1Live::route();
die "queue changed
" unless $Globals::ai_seq_args[0] == $map_route && $map_route->{ST_subtask} == $route;
die "route
" unless $got->{dest}[0] == 5 && @{$got->{steps}} == 2 && $got->{steps}[1][1] == 4;
die "target
" unless R1Live::target_id() eq '0102';
print "ok\n";
"""


class Live(unittest.TestCase):
    def test_route_walk_reads_without_touching_the_ai_queue(self):
        # Regression: walking the loop alias into ST_subtask replaced OpenKore's queued route
        # task, and OpenKore died at Actor.pm processTask ("getStatus" on unblessed reference).
        exe = perl()
        env = dict(os.environ, R1_OBSERVER_DIR=str(ROOT), R1_LIVE=str(ROOT/'bridge/r1/r1_live.pl'))
        r = subprocess.run([exe, f'-I{OPENKORE/"src"}', f'-I{OPENKORE/"src/deps"}', f'-I{ROOT/"bridge/lib"}',
                            '-e', LIVE_ROUTE_CHECK], capture_output=True, text=True, timeout=60, env=env)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, 'ok'), r.stderr[-2000:])

    def test_live_frames_only_while_a_viewer_asks(self):
        body = text('r1_live.pl')
        self.assertIn("return unless in_game() && wanted();", body)
        self.assertIn("rename(", body)
        self.assertNotIn('events.jsonl', body.split('package R1Live;')[1].replace('writes nothing to events.jsonl', ''))


class Events(unittest.TestCase):
    def test_events_are_utf8_json_lines(self):
        exe = perl()
        with tempfile.TemporaryDirectory() as temp:
            script = ('use R1Log; R1Log::event(npc_talk => {name => "Se\\x{f1}or Kafra", msg => "\\x{2192} ok"});'
                      'R1Log::event(sample => {connected => 0});')
            r = subprocess.run([exe, f'-I{ROOT/"bridge/lib"}', '-e', script], capture_output=True, text=True,
                               timeout=30, env=dict(os.environ, R1_OBSERVER_DIR=temp))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn('Wide character', r.stderr)
            raw = (Path(temp)/'events.jsonl').read_bytes()
            lines = [json.loads(line) for line in raw.decode('utf-8').splitlines()]  # strict: no replacement
        self.assertEqual([e['type'] for e in lines], ['npc_talk', 'sample'])
        self.assertEqual((lines[0]['name'], lines[0]['msg']), ('Señor Kafra', '→ ok'))
        self.assertIsInstance(lines[0]['t'], float)

    def test_every_r1_plugin_writes_through_r1log(self):
        for name in ('r1_observer.pl', 'r1_reload.pl', 'r1_flee.pl', 'r1_equip.pl'):
            with self.subTest(plugin=name):
                self.assertIn('use R1Log;', text(name))
                self.assertNotIn("'>>'", text(name))  # no private event writer


class Contract(unittest.TestCase):
    def test_sample_carries_what_the_supervisor_reads(self):
        body = re.search(r'(?ms)^sub sample \{(.*?)^\}', text('r1_observer.pl')).group(1)
        keys = set(re.findall(r'(\w+) =>', body))
        # summarize, facts_of, ready_for_first_job, field_history and the approach check.
        needed = {'connected', 'map', 'x', 'y', 'hp_max', 'dead', 'sitting', 'zeny', 'points_skill', 'job_id',
                  'equipped', 'stats', 'level', 'ai', 'inventory'}
        self.assertLessEqual(needed, keys)

    def test_samples_and_reloads_do_not_need_auto_ai(self):
        """OpenKore calls AI_pre only with --ai=auto; the first-job step runs --ai=manual."""
        self.assertIn("['mainLoop_post', \\&tick]", text('r1_observer.pl'))
        self.assertIn("['mainLoop_post', \\&tick]", text('r1_reload.pl'))
        self.assertIn('!in_game()', text('r1_observer.pl'))
        # Acting plugins stay on AI_pre: inactive outside auto.
        self.assertIn("['AI_pre', \\&tick]", text('r1_flee.pl'))
        self.assertIn("['AI_pre', \\&tick]", text('r1_equip.pl'))

    def test_reload_takes_the_request_atomically_and_needs_an_id(self):
        body = text('r1_reload.pl')
        self.assertLess(body.index('rename($path, $taken)'), body.index("open(my $in, '<', $taken)"))
        self.assertIn('return unless length $id', body)

    def test_equip_requests_are_bounded_and_confirmed_by_samples(self):
        body = text('r1_equip.pl')
        for pattern in (r'messageSender', r'Commands::', r'configModify', r'AI::queue'):
            self.assertIsNone(re.search(pattern, body), pattern)
        self.assertIn('MAX_TRIES', body)
        self.assertIn('equip_requested', body)
        self.assertIn('!$_->{equipped}', body)  # an unworn copy

    def test_first_job_turns_the_frozen_local_recovery_off(self):
        bridge = (ROOT/'bridge/openkore/m1_bridge.pl').read_text(encoding='utf-8')
        self.assertIn("($cfg->{local_recovery} // 1)", bridge)
        self.assertIn('recovery_tick() if $ready && local_recovery();', bridge)
        self.assertIn("'local_recovery': False", (ROOT/'scripts/run_r1.py').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()


SOCIAL_CHECK = r"""
BEGIN { package Plugins; our %h; sub register {} sub addHooks { shift; $h{$_->[0]} = $_->[1] for @_; 1 } sub delHooks {}
        $INC{'Plugins.pm'} = 1; }
package FakeNet; sub getState { Network::IN_GAME() }
package FakeField; sub baseName { 'prt_fild08' }
package FakeList; sub getItems { $_[0]{items} }
package main;
do $ENV{R1_SOCIAL} or die "load: $@ $!";
$Globals::net = bless {}, 'FakeNet'; $Globals::char = {}; $Globals::field = bless {}, 'FakeField';
my $nilo = {ID => 'A', name => 'Nilo', lv => 16, jobID => 1, pos_to => {x => 10, y => 20}};
my $pending = {ID => 'B', name => undef, pos_to => {x => 1, y => 1}};
$Globals::playersList = bless {items => [$nilo, $pending]}, 'FakeList';
R1Social::scan();                       # Nilo appears; the unnamed player is not reported yet
$Plugins::h{packet_pubMsg}->(undef, {MsgUser => 'Nilo', Msg => "hi\x{2192}\n" . ('x' x 300)});
$Plugins::h{packet_partyMsg}->(undef, {MsgUser => 'Nilo', Msg => 'party'});
$Plugins::h{incoming_deal}->(undef, {name => 'Nilo'});
$Globals::playersList->{items} = [];
no warnings 'redefine'; *Time::HiRes::time = sub { 1e10 }; *R1Social::time = sub { 1e10 };
R1Social::scan();                       # Nilo leaves
print "ok\n";
"""


class Social(unittest.TestCase):
    def test_perceives_chat_presence_and_deals_only(self):
        exe = perl()
        with tempfile.TemporaryDirectory() as temp:
            env = dict(os.environ, R1_OBSERVER_DIR=temp, R1_SOCIAL=str(ROOT/'bridge/r1/r1_social.pl'))
            r = subprocess.run([exe, f'-I{OPENKORE/"src"}', f'-I{OPENKORE/"src/deps"}', f'-I{ROOT/"bridge/lib"}',
                                '-e', SOCIAL_CHECK], capture_output=True, text=True, timeout=60, env=env)
            self.assertEqual((r.returncode, r.stdout.strip()), (0, 'ok'), r.stderr[-2000:])
            events = [json.loads(line) for line in (Path(temp)/'events.jsonl').read_bytes().decode('utf-8').splitlines()]
        self.assertEqual([(e['type'], e.get('event') or e.get('channel') or e.get('from')) for e in events],
                         [('seen', 'appear'), ('chat', 'public'), ('chat', 'party'), ('deal_offer', 'Nilo'), ('seen', 'leave')])
        self.assertEqual((events[0]['name'], events[0]['x'], events[0]['map']), ('Nilo', 10, 'prt_fild08'))
        text_ = events[1]['text']
        self.assertTrue(text_.startswith('hi\u2192 x') and len(text_) == 240, text_)

    def test_sends_nothing(self):
        body = text('r1_social.pl')
        for forbidden in ('sendMessage', 'Commands::run', 'messenger', '$messageSender', 'configModify'):
            self.assertNotIn(forbidden, body)


ACT_CHECK = r"""
BEGIN { package Plugins; sub register {} sub addHooks { 1 } sub delHooks {} $INC{'Plugins.pm'} = 1; }
package FakeNet; sub getState { Network::IN_GAME() }
package FakeField; sub baseName { 'prt_fild08' }
package FakeList; sub getItems { $_[0]{items} }
package main;
our @SENT;
do $ENV{R1_ACT} or die "load: $@ $!";
{ no warnings 'redefine'; *Misc::sendMessage = sub { push @SENT, [@_[1..3]] }; }
$Globals::net = bless {}, 'FakeNet'; $Globals::char = {pos_to => {x => 100, y => 100}};
$Globals::field = bless {}, 'FakeField';
$Globals::playersList = bless {items => [{name => 'Nilo', pos_to => {x => 108, y => 100}},
                                         {name => 'Far', pos_to => {x => 113, y => 100}}]}, 'FakeList';
my $t = 1000; { no warnings 'redefine'; *R1Act::time = sub { $t }; }
my @requests = (
  '{"id":"a","action":"say","channel":"public","text":"Hi Nilo!"}',
  '{"id":"b","action":"say","channel":"public","text":"too soon"}',
  '{"id":"c","action":"say","channel":"public","text":"@warp prontera"}',
  '{"id":"d","action":"deal_open","channel":"public","text":"x"}',
  '{"id":"e","action":"say","channel":"party","text":"no party"}',
  '{"id":"f","action":"say","channel":"whisper","text":"hey"}',
  '{"id":"g","action":"say","channel":"whisper","to":"Nilo","text":"' . ('x' x 121) . '"}',
  'not json',
  '{"id":"h","action":"say","channel":"whisper","to":"Nilo","text":"psst"}',
  '{"id":"i","action":"say","channel":"public","near":"Gone","text":"Hi Gone!"}',
  '{"id":"j","action":"say","channel":"public","near":"Far","text":"Hi Far!"}',
  '{"id":"k","action":"say","channel":"public","near":"Nilo","text":"Hi again!"}',
);
for my $r (@requests) {
  open(my $fh, '>', "$ENV{R1_OBSERVER_DIR}/act.request") or die; print $fh $r; close $fh;
  $t += ($r =~ /"id":"[hk]"/ ? 10 : 2);
  R1Act::tick();
}
print join('|', map { join(',', map { $_ // '' } @$_) } @SENT), "\n";
"""


class Act(unittest.TestCase):
    def test_only_whitelisted_say_with_limits(self):
        exe = perl()
        with tempfile.TemporaryDirectory() as temp:
            env = dict(os.environ, R1_OBSERVER_DIR=temp, R1_ACT=str(ROOT/'bridge/r1/r1_act.pl'))
            r = subprocess.run([exe, f'-I{OPENKORE/"src"}', f'-I{OPENKORE/"src/deps"}', f'-I{ROOT/"bridge/lib"}',
                                '-e', ACT_CHECK], capture_output=True, text=True, timeout=60, env=env)
            self.assertEqual(r.returncode, 0, r.stderr[-2000:])
            self.assertEqual(r.stdout.strip(), 'c,Hi Nilo!,|pm,psst,Nilo|c,Hi again!,')
            events = [json.loads(line) for line in (Path(temp)/'events.jsonl').read_bytes().decode('utf-8').splitlines()]
        got = [(e['type'], e['id'], e.get('error', '')) for e in events]
        self.assertEqual(got, [
            ('act_done', 'a', ''), ('act_failed', 'b', 'rate limit: too soon'),
            ('act_failed', 'c', 'commands are not allowed'), ('act_failed', 'd', 'action not allowed'),
            ('act_failed', 'e', 'party chat without a party'), ('act_failed', 'f', 'whisper needs a name'),
            ('act_failed', 'g', 'text too long'), ('act_failed', 'unknown', 'malformed request'),
            ('act_done', 'h', ''), ('act_failed', 'i', 'peer not in view'), ('act_failed', 'j', 'peer too far'),
            ('act_done', 'k', '')])
