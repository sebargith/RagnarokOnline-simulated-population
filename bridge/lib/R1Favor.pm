# One optional, expiring local favor. Only the live actor supplies a destination or skill target.
package R1Favor;
use strict;
use warnings;
use Time::HiRes qw(time);
use Globals qw($char $field $accountID $playersList %config @ai_seq @ai_seq_args);
use AI ();
use Skill ();
use R1Log;

my %seconds = (come => 45, follow => 180, wait => 60, heal => 12);
my $task;
sub active { defined $task }

sub report {
    my ($phase, $reason, $distance) = @_;
    R1Log::event(favor => {phase => $phase, reason => $reason, distance => $distance,
        map { $_ => $task->{$_} } qw(ticket kind peer channel map)});
}

sub stop_walk {
    # A fight can suspend this task behind an attack. Remove just our route in either position.
    for (my $i = $#ai_seq; $i >= 0; --$i) {
        next unless ($ai_seq[$i] eq 'route' || $ai_seq[$i] eq 'move')
            && ($ai_seq_args[$i]{r1_ticket} // '') eq $task->{ticket};
        splice @ai_seq, $i, 1;
        splice @ai_seq_args, $i, 1;
    }
}

sub finish {
    my ($why) = @_;
    return unless $task;
    stop_walk();
    report('ended', $why);
    undef $task;
}

sub target {
    my ($p) = @_;
    return unless $p && !$p->{dead};
    my $point = R1Observer::current_pos($p);
    my $distance = R1Observer::distance(scalar R1Observer::current_pos($char), $point);
    return ($point, $distance) if defined $distance && $distance <= R1Observer::NEAR();
    return;
}

sub party_ok {
    my ($r, $id) = @_;
    return 1 if $r->{channel} ne 'party';
    return defined $r->{party} && ($char->{party}{name} // '') eq $r->{party} && R1Observer::local_member($id);
}

sub healthy {
    return !$char->{dead} && !$char->{sitting} && $char->{hp_max} && $char->{hp} >= .6 * $char->{hp_max};
}

# R1Act calls the returned closure only after the rate and busy checks.
sub prepare {
    my ($r) = @_;
    my ($peer, $kind) = ($r->{peer} // '', $r->{kind} // '');
    return 'invalid request' unless $peer =~ /^[^\x00-\x1f\x7f]{1,23}$/ && ($r->{channel} // '') =~ /^(public|party|whisper)$/;
    return 'expired request' unless ($r->{expires} // '') =~ /^\d+(?:\.\d+)?$/ && time <= $r->{expires} && $r->{expires} <= time + 6;
    return 'different favor' if $task && ($peer ne $task->{peer} || ($r->{previous} // '') ne $task->{ticket});
    if ($kind eq 'stop') {
        return 'no active favor' unless $task;
        return ('', sub { finish('cancelled') }, channel => $r->{channel});
    }
    return 'unknown or disabled favor' unless $seconds{$kind} && $config{r1_favors};
    return 'previous favor ended' if !$task && ($r->{previous} // '') ne '';
    return 'not ready' unless healthy() && ($r->{map} // '') eq $field->baseName
        && $field->baseName eq ($config{lockMap} // '') && !AI::inQueue(qw(attack skill_use NPC buyAuto sellAuto storageAuto));
    my ($player) = grep { ($_->{name} // '') eq $peer } @{$playersList->getItems};
    my ($p, $dist) = target($player);
    return 'unseen' unless $p && $player->{ID} ne $accountID && party_ok($r, $player->{ID});
    my $id = $player->{ID};
    my $lv;
    if ($kind eq 'heal') {
        my $hp = R1Observer::party_hp()->{$peer};
        return 'not a wounded ally' unless R1Observer::local_member($id) && $dist <= 8 && $hp
            && $hp->[0] > 0 && $hp->[0] < .9 * $hp->[1];
        $lv = $char->{skills}{AL_HEAL} && $char->{skills}{AL_HEAL}{lv};
        return 'heal unavailable' unless $config{r1_favor_heal} && $lv && !$char->{muted};
        my $cost = Skill->new(auto => 'AL_HEAL')->getSP($lv);
        return 'insufficient sp' unless $cost && $char->{sp_max} && $char->{sp} - $cost >= .2 * $char->{sp_max};
    }
    return ('', sub {
        finish('replaced') if $task;
        R1Follow::stop_follow();
        $config{follow} = 0;
        AI::dequeue() while AI::is(qw(move route)) && AI::args()->{isRandomWalk};
        $task = {kind => $kind, ticket => $r->{id}, channel => $r->{channel}, party => $r->{party},
                 map => $field->baseName, peer => $peer, id => $id, until => time + $seconds{$kind}, progress => time};
        report('started', 'accepted', $dist);
        AI::ai_skillUse('AL_HEAL', $lv, 0, 0, $id) if $kind eq 'heal';
    }, channel => $r->{channel});
}

sub skill {
    my $h = $_[1];
    finish('heal_observed') if $task && $task->{kind} eq 'heal' && ($h->{skillID} // 0) == 28
        && ($h->{sourceID} // '') eq $accountID && ($h->{targetID} // '') eq $task->{id};
}

sub tick {
    return unless $task;
    my $now = time;
    return finish('expired') if $now >= $task->{until};
    return finish('interrupted') unless $config{r1_favors} && $field->baseName eq $task->{map}
        && $task->{map} eq ($config{lockMap} // '') && healthy() && party_ok($task, $task->{id})
        && !AI::inQueue(qw(buyAuto sellAuto storageAuto NPC));
    return if $task->{kind} eq 'heal';  # one attempt only, wait for the server's skill event
    if (AI::inQueue('attack', 'skill_use')) {
        report('paused', 'combat') unless $task->{paused};
        $task->{paused} = 1;
        return;
    }
    if (delete $task->{paused}) {
        $task->{progress} = $now;
        report('resumed', 'safe');
    }
    return if $task->{kind} eq 'wait';
    my $actor = $playersList->getByID($task->{id});
    my ($p, $dist) = target($actor);
    if (!$p || ($actor->{name} // '') ne $task->{peer}) {
        stop_walk();
        $task->{lost} //= $now;
        return finish('lost') if $now - $task->{lost} >= 8;
        return;
    }
    delete $task->{lost};
    if ($dist <= 4) {
        stop_walk();
        $task->{progress} = $now;
        report('arrived', 'in_range', $dist) unless $task->{near};
        $task->{near} = 1;
        # Being near each other is observable. It does not prove who did the walking.
        return finish('in_range') if $task->{kind} eq 'come';
        return;
    }
    delete $task->{near};
    my $origin = $char->{pos};
    if ($task->{goal} && R1Observer::valid_pos($origin) &&
        R1Observer::distance($origin, $task->{goal}) < R1Observer::distance($task->{from}, $task->{goal})) {
        $task->{progress} = $now;
        $task->{from} = {%$origin};
    }
    return finish('stalled') if $now - $task->{progress} > 30;
    return unless AI::isIdle() && R1Observer::valid_pos($origin);
    $task->{from} = {%$origin};
    $task->{goal} = {%$p};
    $char->route($field->baseName, int($p->{x}), int($p->{y}), noMapRoute => 1,
        isFollow => 1, maxRouteTime => 6, distFromGoal => 3);
    AI::args()->{r1_ticket} = $task->{ticket} if AI::is('route') && AI::args()->{isFollow};
}

1;
