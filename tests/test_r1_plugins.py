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


FOLLOW_CHECK = r"""
BEGIN { package Plugins; sub register {} sub addHooks { 1 } sub delHooks {} $INC{'Plugins.pm'} = 1; }
do $ENV{R1_FOLLOW} or die "load: $@ $!";
package main;
$Globals::accountID = 'me';
my $want = 'Tarin, Nilo,Bram';
my %p = (me => {name => 'Lia', online => 1, map => 'f.gat'}, t => {name => 'Tarin', online => 1, map => 'prontera.gat'},
    n => {name => 'Nilo', online => 0, map => 'f.gat'}, b => {name => 'Bram', online => 1, map => 'f.gat'},
    x => {name => 'Stranger', online => 1, map => 'f.gat'});
sub is { die "$_[2]: got '$_[0]'\n" unless $_[0] eq $_[1] }
is(R1Follow::choose($want, \%p, 'f', ''), 'Bram', 'only one here');
$p{n}{online} = 1;
is(R1Follow::choose($want, \%p, 'f', ''), 'Nilo', 'order of preference');
is(R1Follow::choose($want, \%p, 'f', 'Bram'), 'Bram', 'keeps a valid target');
$p{b}{map} = 'prontera.gat';
is(R1Follow::choose($want, \%p, 'f', 'Bram'), 'Nilo', 'the target left the field');
is(R1Follow::choose($want, {me => $p{me}, x => $p{x}}, 'f', ''), '', 'nobody wanted');
is(R1Follow::choose(undef, \%p, 'f', ''), '', 'no rule');
$p{b}{pos} = {x => 60, y => 50};
is(R1Follow::far({x => 50, y => 50}, \%p, 'Bram'), 0, 'close enough');
is(R1Follow::far({x => 40, y => 50}, \%p, 'Bram'), 1, 'beyond the leash');
is(R1Follow::far({x => 40, y => 50}, \%p, 'Nilo'), 0, 'position unknown');
is(R1Follow::on_member({dmgToParty => 5}), 1, 'hits a member');
is(R1Follow::on_member({dmgFromParty => 5}), 0, 'only attacked by the party');
is(R1Follow::on_member({dmgToParty => 5, missedYou => 1}), 0, 'already on me');
print "ok\n";
"""


class Follow(unittest.TestCase):
    def test_choice_of_the_member_to_follow(self):
        env = dict(os.environ, R1_OBSERVER_DIR=str(ROOT), R1_FOLLOW=str(ROOT/'bridge/r1/r1_follow.pl'))
        r = subprocess.run([perl(), f'-I{OPENKORE/"src"}', f'-I{OPENKORE/"src/deps"}', f'-I{ROOT/"bridge/lib"}',
                            '-e', FOLLOW_CHECK], capture_output=True, text=True, timeout=60, env=env)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, 'ok'), r.stderr[-2000:])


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
                  'equipped', 'stats', 'level', 'ai', 'inventory', 'sp', 'sp_max', 'skills'}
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
$Globals::char->{party} = {joined => 1, name => 'Nilo group',
    users => {A => {name => 'Nilo', admin => 1, online => 1}, C => {name => 'Tarin', online => 0}}};
R1Social::scan();                       # Nilo leaves the view; the party is reported once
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
        self.assertEqual([(e['type'], e.get('event') or e.get('channel') or e.get('from') or e.get('party')) for e in events],
                         [('party_state', ''), ('seen', 'appear'), ('chat', 'public'), ('chat', 'party'),
                          ('deal_offer', 'Nilo'), ('party_state', 'Nilo group'), ('seen', 'leave')])
        self.assertEqual((events[1]['name'], events[1]['x'], events[1]['map']), ('Nilo', 10, 'prt_fild08'))
        self.assertEqual((events[0]['joined'], events[0]['members']), (False, []))
        self.assertEqual({k: events[5][k] for k in ('joined', 'leader', 'members', 'online')},
                         {'joined': True, 'leader': 'Nilo', 'members': ['Nilo', 'Tarin'], 'online': ['Nilo']})
        text_ = events[2]['text']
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


PARTY_CHECK = r"""
BEGIN { package Plugins; our %h; sub register {} sub addHooks { shift; $h{$_->[0]} = $_->[1] for @_; 1 } sub delHooks {}
        $INC{'Plugins.pm'} = 1; }
package FakeNet; sub getState { Network::IN_GAME() }
package FakeField; sub baseName { 'prt_fild08' }
package FakeList; sub getItems { $_[0]{items} }
package FakeSender; our @SENT; our $AUTOLOAD;
sub AUTOLOAD { my $self = shift; (my $n = $AUTOLOAD) =~ s/.*:://; return if $n eq 'DESTROY'; push @SENT, join(',', $n, @_) }
package main;
do $ENV{R1_ACT} or die "load: $@ $!";
$Globals::net = bless {}, 'FakeNet'; $Globals::char = {pos_to => {x => 100, y => 100}};
$Globals::field = bless {}, 'FakeField'; $Globals::messageSender = bless {}, 'FakeSender'; $Globals::accountID = 'ME';
$Globals::playersList = bless {items => [{name => 'Tarin', pos_to => {x => 104, y => 100}},
                                         {name => 'Far', pos_to => {x => 120, y => 100}}]}, 'FakeList';
my $t = 1000; { no warnings 'redefine'; *R1Act::time = sub { $t }; }
sub request { my ($r) = @_; open(my $fh, '>', "$ENV{R1_OBSERVER_DIR}/act.request") or die; print $fh $r; close $fh;
              $t += 6; R1Act::tick() }
request('{"id":"a","action":"party_invite","to":"Tarin"}');            # not in a party
request('{"id":"b","action":"party_create","name":"@bad"}');
request('{"id":"c","action":"party_create","name":"Nilo group"}');
$Globals::char->{party} = {joined => 1, name => 'Nilo group', users => {ME => {name => 'Nilo', admin => 1}}};
request('{"id":"d","action":"party_create","name":"Again"}');
request('{"id":"e","action":"party_invite","to":"Far"}');
request('{"id":"f","action":"party_invite","to":"Tarin"}');
$Globals::char->{party}{users}{ME}{admin} = 0;
request('{"id":"g","action":"party_invite","to":"Tarin"}');
delete $Globals::char->{party};
request('{"id":"h","action":"party_reply","party":"Nilo group","accept":true}');   # nothing pending
%Globals::incomingParty = (ID => 'P1', ACK => '02C7');
$Plugins::h{party_invite}->(undef, {partyName => 'Nilo group'});
request('{"id":"i","action":"party_reply","party":"Other","accept":true}');
request('{"id":"j","action":"party_reply","party":"Nilo group","accept":true}');
request('{"id":"k","action":"party_leave"}');
print join('|', @FakeSender::SENT), "\n";
"""


TOWN_CHECK = PARTY_CHECK[:PARTY_CHECK.index("request('{")] + r"""
my %busy; my @done;
{ no warnings 'redefine'; *AI::inQueue = sub { $busy{$_[0]} }; *AI::queue = sub { push @done, "queue $_[0]" };
  *AI::StorageSellBuy_aiClear = sub { push @done, 'clear' }; *Plugins::callHook = sub {}; }
sub town { request('{"id":"' . $_[0] . '","action":"town"}') }
town('off');
%Globals::config = (sellAuto => 1, sellAuto_npc => 'prontera 1 1', lockMap => 'moc_fild02');
town('map');
$Globals::config{lockMap} = 'prt_fild08';
$busy{attack} = 1; town('fight'); %busy = (buyAuto => 1); town('trip'); %busy = ();
$Globals::char->{dead} = 1; town('dead'); $Globals::char->{dead} = 0;
town('go');
print join('|', @done), "\n";
"""


LIFE_CHECK = r"""
BEGIN { package Plugins; our %h; sub register {} sub addHooks { $h{$_->[0]} = $_->[1] for @_; 1 } sub delHooks {} sub callHook {}
        $INC{'Plugins.pm'} = 1;
        package Commands; $INC{'Commands.pm'} = 1; sub run { push @main::LOG, $_[0]; $Globals::char->{sitting} = $_[0] eq 'sit' ? 1 : 0 } }
package FakeNet; sub getState { Network::IN_GAME() }
package FakeField; our $map = 'prt_fild08'; sub baseName { $map }
package FakeChar; sub route { push @main::LOG, "route:$_[1],$_[2],$_[3]" }
package main;
our (@LOG, %busy);
do $ENV{R1_LIFE} or die "load: $@ $!";
my $t = 1000;
{ no warnings 'redefine';
  *R1Life::time = sub { $t }; *AI::clear = sub {}; *AI::inQueue = sub { grep { $busy{$_} } @_ }; }
$Globals::net = bless {}, 'FakeNet'; $Globals::field = bless {}, 'FakeField';
$Globals::char = bless {pos_to => {x => 5, y => 5}}, 'FakeChar';
sub step { $t += $_[0] // 2; $Plugins::h{AI_pre}->(); push @LOG, '.' }
sub held { my %a; $Plugins::h{'AI/lockMap'}->(undef, \%a); $a{return} ? 'held' : 'free' }
push @LOG, R1Life::stops([{map => 'x;quit', x => 1, y => 1, seconds => 5}]), R1Life::stops([]), held();
my $go = [{map => 'prontera', x => 150, y => 175, sit => 1, seconds => 30}];
R1Life::start(R1Life::stops($go)); push @LOG, held();
step(); $FakeField::map = 'prontera'; $Globals::char->{pos_to} = {x => 150, y => 176};
step(); step(); step(40); push @LOG, held(), '|';
R1Life::start(R1Life::stops([{here => 1, sit => 1, seconds => 30}]));
step(); $busy{attack} = 1; $Globals::char->{sitting} = 0; step(); push @LOG, held();
print join(' ', @LOG), "\n";
"""


HURT_CHECK = r"""
BEGIN { package Plugins; our %h; sub register {} sub addHooks { $h{$_->[0]} = $_->[1] for @_; 1 } sub delHooks {}
        $INC{'Plugins.pm'} = 1; }
package FakeMobs; sub getByID { $_[1] eq 'MOB' ? {nameID => 1019} : undef }
package main;
do $ENV{R1_OBSERVER} or die "load: $@ $!";
$Globals::accountID = 'ME'; $Globals::monstersList = bless {}, 'FakeMobs';
$Globals::char = {hp_max => 100, party => {joined => 1, users => {PAL => {name => 'Lia'}}}};
my $hit = $Plugins::h{packet_attack}; my $skill = $Plugins::h{packet_skilluse};
$hit->(undef, {sourceID => 'MOB', targetID => 'ME', dmg => $_}) for 29, 30;
$hit->(undef, {sourceID => 'ME', targetID => 'MOB', dmg => 90});
$skill->(undef, {sourceID => 'MOB', targetID => 'PAL', damage => 280, skillID => 169});
$skill->(undef, {sourceID => 'MOB', targetID => 'STRANGER', damage => 280, skillID => 169});
"""


DEAL_CHECK = r"""
BEGIN { package Plugins; our %h; sub register {} sub addHooks { shift; push @{$h{$_->[0]}}, $_->[1] for @_; 1 } sub delHooks {}
        $INC{'Plugins.pm'} = 1; }
package FakeNet; sub getState { Network::IN_GAME() }
package FakeField; sub baseName { 'prt_fild08' }
package FakeList; sub getItems { $_[0]{items} }
package FakeChar; sub inventory { $_[0]{inv} } sub route { push @main::LOG, 'route' }
package FakeSender; our $AUTOLOAD;
sub AUTOLOAD { my $self = shift; (my $n = $AUTOLOAD) =~ s/.*:://; return if $n eq 'DESTROY'; push @main::LOG, $n }
package main;
our @LOG;
do $ENV{R1_ACT} or die "load: $@ $!";
my $t = 1000;
{ no warnings 'redefine';
  *R1Act::time = sub { $t };
  *Misc::deal = sub { push @LOG, 'deal' }; *Misc::dealAddItem = sub { push @LOG, "add:$_[1]" };
  *AI::clear = sub {}; *AI::is = sub { 0 }; *AI::state = sub { push @LOG, "ai:$_[0]" if @_; 2 }; }
my $wing = {nameID => 601, amount => 6};
$Globals::net = bless {}, 'FakeNet'; $Globals::field = bless {}, 'FakeField';
$Globals::char = bless {pos_to => {x => 100, y => 100}, hp => 90, hp_max => 100,
                        inv => bless({items => [$wing, {nameID => 1107, amount => 1, equipped => 1}]}, 'FakeList')}, 'FakeChar';
$Globals::messageSender = bless {}, 'FakeSender';
my $tarin = {name => 'Tarin', pos_to => {x => 105, y => 100}};
$Globals::playersList = bless {items => [$tarin]}, 'FakeList';
sub request { my ($r) = @_; open(my $fh, '>', "$ENV{R1_OBSERVER_DIR}/act.request") or die; print $fh $r; close $fh;
              $t += 6; R1Act::tick() }
sub step { $t += 1.1; R1Act::deal_tick() }
sub hook { my $n = shift; $_->(undef, @_) for @{$Plugins::h{$n}} }
request('{"id":"a","action":"deal_give","to":"Tarin","item":1107,"amount":1}');  # gear: refused
request('{"id":"b","action":"deal_give","to":"Tarin","item":601,"amount":9}');
request('{"id":"c","action":"deal_give","to":"Tarin","item":601,"amount":1}');   # Tarin 5 cells away
push @LOG, '|';
step();                                    # too far: walks
$tarin->{pos_to} = {x => 102, y => 100};
step();                                    # in range: requests the deal
%Globals::currentDeal = (name => 'Tarin');
step(); step();                            # adds the wing, then finalizes
$Globals::currentDeal{you_finalize} = 1; $Globals::currentDeal{other_finalize} = 1;
step();                                    # trades
$wing->{amount} = 5; %Globals::currentDeal = ();
hook('complete_deal');
step(); step(); step();                    # settles, then reports
push @LOG, '|';
# receiver: a wrong offer is cancelled
request('{"id":"d","action":"deal_expect","from":"Tarin","item":601,"amount":1}');
%Globals::incomingDeal = (name => 'Tarin');
step();                                    # accepts
%Globals::incomingDeal = ();
%Globals::currentDeal = (name => 'Tarin', other => {601 => {amount => 2}}, other_finalize => 1);
step();
push @LOG, '|';
# a sale: the buyer pays only against the exact offer; the seller trades only for exactly the price
%Globals::currentDeal = (); $Globals::char->{zeny} = 30;
request('{"id":"e","action":"deal_expect","from":"Tarin","item":601,"amount":1,"zeny":42}');  # cannot pay
$Globals::char->{zeny} = 1000;
request('{"id":"f","action":"deal_expect","from":"Tarin","item":601,"amount":1,"zeny":42}');
%Globals::currentDeal = (name => 'Tarin', other => {601 => {amount => 1}}, other_finalize => 1);
step();                                    # pays 42 and finalizes
$Globals::currentDeal{you_finalize} = 1;
step();                                    # trades
%Globals::currentDeal = (); hook('complete_deal'); step(); step(); step();
push @LOG, '|';
$wing->{amount} = 5; $tarin->{pos_to} = {x => 101, y => 100};
request('{"id":"g","action":"deal_give","to":"Tarin","item":601,"amount":1,"zeny":42}');
step();                                    # requests
%Globals::currentDeal = (name => 'Tarin'); step(); step();   # adds, finalizes
@Globals::currentDeal{qw(you_finalize other_finalize other_zeny)} = (1, 1, 40);
step();                                    # 40 instead of 42: cancels
push @LOG, '|';
# nobody expects this one: refused after the grace period
%Globals::currentDeal = ();
%Globals::incomingDeal = (name => 'Stranger'); hook('incoming_deal');
step(); $t += 11; step();
print join(',', @LOG), "\n";
"""


class Act(unittest.TestCase):
    def test_deals_are_gifts_of_consumables_step_by_step(self):
        out, events = self.run_perl(DEAL_CHECK)
        self.assertEqual(out, 'ai:1,|,route,deal,add:1,sendDealAddItem,sendDealFinalize,sendDealTrade,ai:2,|,'
                              'ai:1,sendDealReply,sendCurrentDealCancel,ai:2,|,'
                              'ai:1,sendDealAddItem,sendDealFinalize,sendDealTrade,ai:2,|,'
                              'ai:1,deal,add:1,sendDealAddItem,sendDealFinalize,sendCurrentDealCancel,ai:2,|,sendDealReply')
        got = [(e['type'], e['id'], e.get('error', '')) for e in events]
        self.assertEqual(got, [('act_failed', 'a', 'item not giftable'), ('act_failed', 'b', 'bad amount'),
                               ('act_done', 'c', ''), ('act_failed', 'd', 'offer does not match'),
                               ('act_failed', 'e', 'not enough zeny'), ('act_done', 'f', ''),
                               ('act_failed', 'g', 'peer zeny does not match')])
        self.assertEqual((events[5]['zeny'], events[5]['action']), (42, 'deal_receive'))
        done = events[2]
        self.assertEqual({k: done[k] for k in ('action', 'peer', 'item', 'amount', 'before', 'after', 'result')},
                         {'action': 'deal_give', 'peer': 'Tarin', 'item': 601, 'amount': 1, 'before': 6, 'after': 5,
                          'result': 'complete'})

    def test_a_pause_walks_sits_and_gives_the_bot_back(self):
        out, events = self.run_perl(LIFE_CHECK)
        self.assertEqual(out.strip(), 'bad place no stops free held route:prontera,150,175 . sit . . stand . free | '
                                      'sit . . free')
        self.assertEqual([(e['phase'], e.get('why')) for e in events if e['type'] == 'life'],
                         [('start', None), ('arrived', None), ('end', 'time'),
                          ('start', None), ('arrived', None), ('end', 'attacked')])

    def run_perl(self, script):
        exe = perl()
        with tempfile.TemporaryDirectory() as temp:
            env = dict(os.environ, R1_OBSERVER_DIR=temp, R1_ACT=str(ROOT/'bridge/r1/r1_act.pl'),
                       R1_OBSERVER=str(ROOT/'bridge/r1/r1_observer.pl'),
                       R1_LIFE=str(ROOT/'bridge/r1/r1_life.pl'))
            r = subprocess.run([exe, f'-I{OPENKORE/"src"}', f'-I{OPENKORE/"src/deps"}', f'-I{ROOT/"bridge/lib"}',
                                '-e', script], capture_output=True, text=True, timeout=60, env=env)
            self.assertEqual(r.returncode, 0, r.stderr[-2000:])
            events = [json.loads(line) for line in (Path(temp)/'events.jsonl').read_bytes().decode('utf-8').splitlines()]
        return r.stdout.strip(), events

    def test_party_actions_are_bounded_and_explicit(self):
        out, events = self.run_perl(PARTY_CHECK)
        self.assertEqual(out, 'sendPartyOrganize,Nilo group|sendPartyJoinRequestByName,Far|sendPartyJoinRequestByName,Tarin|'
                              'sendPartyJoinRequestByNameReply,P1,1')
        self.assertEqual([(e['type'], e['id'], e.get('error', '')) for e in events], [
            ('act_failed', 'a', 'not in a party'), ('act_failed', 'b', 'bad party name'), ('act_done', 'c', ''),
            ('act_failed', 'd', 'already in a party'), ('act_done', 'e', ''), ('act_done', 'f', ''),
            ('act_failed', 'g', 'not the party leader'), ('act_failed', 'h', 'no pending invite'),
            ('act_failed', 'i', 'invite from another party'), ('act_done', 'j', ''),
            ('act_failed', 'k', 'not in a party')])
        self.assertIs(events[9]['accept'], True)

    def test_a_town_trip_starts_only_from_the_hunt_field_between_fights(self):
        out, events = self.run_perl(TOWN_CHECK)
        self.assertEqual(out, 'clear|queue sellAuto')
        self.assertEqual([(e['id'], e.get('error', '')) for e in events], [
            ('off', 'no sell trip in the profile'), ('map', 'not on the hunt field'), ('fight', 'busy fighting'),
            ('trip', 'already on a trip'), ('dead', 'dead'), ('go', '')])

    def test_only_big_hits_by_monsters_on_the_party_are_reported(self):
        _, events = self.run_perl(HURT_CHECK)
        self.assertEqual([(e['type'], e['mob'], e['damage'], e['skill'], e['who'], e['hp_max']) for e in events],
                         [('hurt', 1019, 30, 0, 'me', 100), ('hurt', 1019, 280, 169, 'Lia', 100)])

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
