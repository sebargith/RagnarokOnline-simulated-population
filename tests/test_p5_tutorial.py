"""P5 step 4: leaving the training grounds by NPC. The Perl dialog/portal contract,
the transcribed script checked against the vendor NPC scripts and walk data, the
checkpointed step machine, the destination planner and the runner hand-off into
the cycle. No game services are used."""
import copy
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from agent import build_policy, hunting
from scripts.build_p5_hunting import walk_map
from test_p5_build import Service, snapshot as p5_snapshot

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT.parent/'vendor'
NOVICE = VENDOR/'rathena/npc/pre-re/jobs/novice/novice.txt'
TABLES = {'monsters': hunting.load_monsters(), 'fields': hunting.load_fields()}
BUILDS = build_policy.load_builds()

PERL = r'''
use JSON::PP;
use M1Travel;
my $ctx = sub { my %o = @_; {manual_ai => 1, hp => 40, recovering => 0, talking => 0, npc => {x => 100, y => 29},
    pos => {x => 100, y => 27}, %o} };
my $sc = sub { my %o = @_; {type => 'npc_script', x => 100, y => 29, choices => ['Apply for training.'], name_reply => 1,
    timeout_s => 60, expect => {map => 'new_1-2', x => 100, y => 70}, %o} };
my $long = 'x' x 65;
my %v = (
    valid => M1Travel::validate_script($sc->(), $ctx->()),
    no_expect => M1Travel::validate_script({%{$sc->()}, expect => undef}, $ctx->()),
    expect_extra => M1Travel::validate_script($sc->(expect => {map => 'new_1-2', x => 1, y => 2, via => 3}), $ctx->()),
    expect_bad_map => M1Travel::validate_script($sc->(expect => {map => 'New 1', x => 1, y => 2}), $ctx->()),
    name_text => M1Travel::validate_script($sc->(name_reply => 'Nilo'), $ctx->()),
    extra_key => M1Travel::validate_script({%{$sc->()}, text => 'hi'}, $ctx->()),
    long_label => M1Travel::validate_script($sc->(choices => [$long]), $ctx->()),
    label_64 => M1Travel::validate_script($sc->(choices => ['x' x 64]), $ctx->()),
    many => M1Travel::validate_script($sc->(choices => [('Yes.') x 33]), $ctx->()),
    timeout => M1Travel::validate_script($sc->(timeout_s => 241), $ctx->()),
    far => M1Travel::validate_script($sc->(), $ctx->(pos => {x => 100, y => 20})),
    talk_unchanged => M1Travel::validate_talk({type => 'npc_talk', x => 100, y => 29, choices => [], timeout_s => 60}, $ctx->()),
);
my $d = sub { my %o = @_; [M1Travel::dialog_step({choices => [], pages => 0, responses => [], %o})] };
my %d = (
    name => $d->(state => 'text', name_reply => 1, name_sent => 0),
    name_twice => $d->(state => 'text', name_reply => 1, name_sent => 1),
    text_not_declared => $d->(state => 'text', name_reply => 0),
    number => $d->(state => 'number', name_reply => 1),
    talk_text => $d->(state => 'text'),
    long_script => $d->(state => 'next', pages => 100, max_pages => 160),
    long_talk => $d->(state => 'next', pages => 12),
);
my $e = {map => 'new_1-3', x => 96, y => 21};
my %o = (
    warped => [M1Travel::script_outcome('completed', 'conversation_closed', $e, {map => 'new_1-3', x => 96, y => 22})],
    wrong_map => [M1Travel::script_outcome('completed', 'conversation_closed', $e, {map => 'new_1-1', x => 96, y => 21})],
    far => [M1Travel::script_outcome('completed', 'conversation_closed', $e, {map => 'new_1-3', x => 99, y => 21})],
    undeclared => [M1Travel::script_outcome('completed', 'conversation_closed', undef, {map => 'new_1-3', x => 96, y => 21})],
    no_warp => [M1Travel::script_outcome('completed', 'conversation_closed', $e, undef)],
    failed => [M1Travel::script_outcome('failed', 'unexpected_menu', $e, undef)],
    closed => [M1Travel::script_outcome('completed', 'conversation_closed', undef, undef)],
);
my $ws = {};
my $obs = {inventory_ready => 0, map => 'new_1-2', inventory => undef, zeny => 0, exp => '1,0,1,0'};
my @settle;
push @settle, M1Travel::stable_warp_snapshot($ws, $obs, 1, 10);
$obs->{inventory_ready} = 1; $obs->{inventory} = '1201:1';
push @settle, M1Travel::stable_warp_snapshot($ws, $obs, 2, 10);
$obs->{inventory} = '1201:1,2301:1';
push @settle, M1Travel::stable_warp_snapshot($ws, $obs, 3, 10);
push @settle, M1Travel::stable_warp_snapshot($ws, $obs, 3.5, 10);
push @settle, M1Travel::stable_warp_snapshot($ws, $obs, 4, 10);
push @settle, M1Travel::stable_warp_snapshot($ws, $obs, 10, 10);
my $walk = sub { my ($m, $x, $y) = @_; {map => $m, x => $x, y => $y, cost => 0, steps => '', enabled => 1} };
my %lut = (
    'new_1-2 73 106' => {source => {map => 'new_1-2', x => 73, y => 106}, dest => {'new_1-2 41 172' => $walk->('new_1-2', 41, 172)}},
    'new_1-2 100 29' => {source => {map => 'new_1-2', x => 100, y => 29}, dest => {
        'new_1-2 100 70' => {%{$walk->('new_1-2', 100, 70)}, steps => 'c r0 c c'}}},
    'new_1-1 148 112' => {source => {map => 'new_1-1', x => 148, y => 112}, dest => {'new_1-2 100 9' => $walk->('new_1-2', 100, 9)}},
);
my $portals = M1Travel::same_map_portals(\%lut);
my $pc = sub { my %o = @_; {manual_ai => 1, hp => 40, map => 'new_1-2', %o} };
my $pa = sub { my %o = @_; {type => 'portal', map => 'new_1-2', x => 73, y => 106, timeout_s => 60, %o} };
my %p = (
    valid => M1Travel::validate_portal($pa->(), $pc->(), $portals),
    npc_warp => M1Travel::validate_portal($pa->(x => 100, y => 29), $pc->(), $portals),
    other_map => M1Travel::validate_portal($pa->(), $pc->(map => 'new_1-1'), $portals),
    extra => M1Travel::validate_portal({%{$pa->()}, to => 'x'}, $pc->(), $portals),
);
my $leg = {map => 'new_1-2', x => 73, y => 106, to_map => 'new_1-2', to => {x => 41, y => 172}};
my $s = sub { my %o = @_; [M1Travel::leg_step({map => 'new_1-2', leg => $leg, phase => 'enter', task_state => 'done',
    pos_to => {x => 73, y => 105}, calc => {x => 73, y => 105}, enter_elapsed => 1, %o})] };
my %l = (
    waiting => $s->(),
    hopped => $s->(warped => {map => 'new_1-2', x => 41, y => 172}),
    elsewhere => $s->(warped => {map => 'new_1-2', x => 100, y => 70}),
    not_taken => $s->(enter_elapsed => 6),
);
print JSON::PP->new->canonical->encode({validate => \%v, dialog => \%d, outcome => \%o, settle => \@settle, portals => $portals,
    portal => \%p, leg => \%l});
'''


class ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        perl = VENDOR/'strawberry-perl/perl/bin/perl.exe'
        perl = str(perl) if perl.exists() else shutil.which('perl')
        if not perl:
            raise unittest.SkipTest('Perl unavailable')
        result = subprocess.run([perl, '-I'+str(ROOT/'bridge/lib'), '-e', PERL], capture_output=True, text=True, timeout=10)
        if result.returncode:
            raise AssertionError(result.stderr)
        cls.data = json.loads(result.stdout)

    def test_script_validation(self):
        v = self.data['validate']
        self.assertIsNone(v['valid'])
        self.assertIsNone(v['label_64'])
        for key in ('no_expect', 'expect_extra', 'expect_bad_map', 'name_text', 'extra_key', 'long_label', 'many'):
            self.assertEqual(v[key], 'invalid_npc_script', key)
        self.assertEqual((v['timeout'], v['far'], v['talk_unchanged']), ('invalid_timeout', 'npc_too_far', None))

    def test_only_the_declared_own_name_is_typed(self):
        d = self.data['dialog']
        self.assertEqual(d['name'], ['name'])
        for key in ('name_twice', 'text_not_declared', 'number', 'talk_text'):
            self.assertEqual(d[key], ['cancel', 'failed', 'input_not_allowed'], key)
        self.assertEqual((d['long_script'], d['long_talk']), (['continue'], ['cancel', 'failed', 'too_many_pages']))

    def test_only_the_declared_warp_completes(self):
        o = self.data['outcome']
        self.assertEqual(o['warped'], ['completed', 'warped'])
        for key in ('wrong_map', 'far', 'undeclared'):
            self.assertEqual(o[key], ['unknown', 'unexpected_warp'], key)
        self.assertEqual(o['no_warp'], ['failed', 'warp_not_observed'])
        self.assertEqual(o['failed'], ['failed', 'unexpected_menu'])
        self.assertEqual(o['closed'], ['completed', 'conversation_closed'])
        self.assertEqual(self.data['settle'], ['waiting', 'waiting', 'waiting', 'waiting', 'stable', 'timeout'])

    def test_same_map_portal(self):
        self.assertEqual(self.data['portals'], {'new_1-2 73 106': {'x': 41, 'y': 172}})
        p = self.data['portal']
        self.assertEqual((p['valid'], p['npc_warp'], p['other_map'], p['extra']),
                         (None, 'not_a_same_map_portal', 'wrong_map', 'invalid_portal'))
        l = self.data['leg']
        self.assertEqual((l['waiting'], l['hopped'], l['elsewhere'], l['not_taken']),
                         ([], ['hopped'], ['final', 'unknown', 'unexpected_warp'], ['final', 'failed', 'portal_not_taken']))

    def test_bridge_wiring(self):
        bridge = (ROOT/'bridge/openkore/m1_bridge.pl').read_text(encoding='utf-8')
        self.assertIn("sendTalkText($p->{npc_bin}, $char->{name})", bridge)
        self.assertEqual(bridge.count('sendTalkText'), 1)  # No other text input path.
        self.assertIn("'Network::Receive::map_changed', \\&map_changed", bridge)
        self.assertIn('877[0-3]', bridge)  # 8772/8773: R1 profiles


def npc_block(text, map_name, x, y):
    lines = text.splitlines()
    head = re.compile(rf'^{re.escape(map_name)},{x},{y},\d+\tscript\t')
    start = next(i for i, l in enumerate(lines) if head.match(l))
    end = next((i for i in range(start+1, len(lines)) if re.match(r'^[a-z0-9_-]+,\d+,\d+', lines[i])), len(lines))
    return '\n'.join(lines[start:end])


def selects(block):
    return [s.split(':') for s in re.findall(r'select\(\s*"([^"]*)"', block)]


def walk_component(name, start):
    width, height, cells = walk_map(name)
    ok = lambda x, y: 0 <= x < width and 0 <= y < height and cells[y*width + x] & 1
    seen, todo = {start}, [start]
    while todo:
        x, y = todo.pop()
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                c = (x+dx, y+dy)
                if c not in seen and ok(*c):
                    seen.add(c); todo.append(c)
    return seen



def nilo(**changes):
    snap = p5_snapshot(points_free=48, stats={k: {'value': 1, 'cost': 2} for k in ('str', 'agi', 'vit', 'int', 'dex', 'luk')})
    snap['level'] = {'base': 1, 'job': 1, 'exp': 0, 'exp_max': 9, 'job_exp': 0, 'job_exp_max': 10}
    snap.update(name='Nilo', hp=40, hp_max=40, map='new_3-1', position={'x': 53, 'y': 111}, executor='openkore_route',
                recovery='none', zeny=0, weight=10, weight_max=2030, ground_items=[], monsters=[], npcs=[],
                explore_candidates=[])
    snap.update(changes)
    return snap


def evidence(before='1201:1,2301:1', after=None, warped=None, zeny=0, **extra):
    return {'before': {'inventory': before, 'zeny': zeny}, 'after': {'inventory': after or before, 'zeny': zeny},
            'warped': warped, 'changed': [], 'chosen': [], 'pages': 3, **extra}



if __name__ == '__main__':
    unittest.main()
