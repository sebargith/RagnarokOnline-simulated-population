# R5: stay near a party member, so party skills (OpenKore partySkill, 8 cells) can reach someone.
# OpenKore's own follow does the walking (ai_partyfollow: the positions the server shares inside a party),
# but it can stand still when party positions disappear. This plugin manages OpenKore's follow and
# followTarget: the first name of r1_follow (config.txt, comma-separated, in order of preference) that is
# online in this party and on this same field, and only on the hunt field. With nobody to follow, follow is
# off and the character hunts alone as usual. A target is kept while it stays valid. Changes are follow events.
package R1Follow;
use strict;
use warnings;
use Time::HiRes qw(time);
use Globals qw($char $field $net %config $accountID);
use Plugins;
use Network;
use AI ();
use R1Log;
use R1Favor ();

use constant POLL_S => 2;

R1Log::dir();
use constant {RETRY_S => 30, RELEASE_S => 60, COOLDOWN_S => 120};
my ($last, $target, $hooks) = (0, '');
my $free_attack;  # attackAuto of the profile, while the leash holds it at 1 (only what attacks this bot)
my (%watch, %released);

Plugins::register('r1_follow', 'R1 follow a party member on the same field', \&unload);
$hooks = Plugins::addHooks(['AI_pre', \&tick],
    ['AI/lockMap', sub { $_[1]{return} = 1 if R1Favor::active() }],
    ['ai_processRandomWalk', sub { $_[1]{return} = 1 if R1Favor::active() }],
    ['packet_skilluse', \&R1Favor::skill],
    ['disconnected', \&reset_follow], ['Network::Receive::map_changed', \&reset_follow],
    # Condition r1_on_member of a monsterSkill block (tank's Provoke): the monster is fighting a party member,
    # not this character. OpenKore's own is_aggressive_party also counts every monster the party only attacks.
    ['checkMonsterCondition', sub { my $a = $_[1];
        $a->{return} = 0 if $config{"$a->{prefix}_r1_on_member"} && !on_member($a->{monster}) }]);

sub on_member {
    my ($m) = @_;
    return 0 if $m->{dmgToYou} || $m->{missedYou} || $m->{castOnToYou};
    return $m->{dmgToParty} || $m->{missedToParty} || $m->{castOnToParty} ? 1 : 0;
}

# The member to follow now, or ''. $members: party users by ID (name, online, map 'field.gat').
sub choose {
    my ($wanted, $members, $map, $current) = @_;
    my %here;
    for my $id (keys %{$members || {}}) {
        my $m = $members->{$id};
        next if defined $accountID && $id eq $accountID;
        (my $on = $m->{map} // '') =~ s/\.gat$//;
        $here{$m->{name}} = 1 if $m->{online} && defined $m->{name} && $on eq $map;
    }
    my @wanted = grep { $_ ne '' } split /\s*,\s*/, $wanted // '';
    return $current if $current ne '' && $here{$current} && grep { $_ eq $current } @wanted;
    for (@wanted) { return $_ if $here{$_} }
    return '';
}

sub stop_follow {
    # Same ownership check as OpenKore's adjust_follow. Leave all unrelated tasks alone.
    AI::dequeue() while AI::is(qw(move route)) && AI::args()->{isFollow};
    AI::clear('follow') if AI::inQueue('follow');
    %watch = ();
}

sub reset_follow {
    R1Favor::finish('interrupted');
    stop_follow();
    $target = $config{followTarget} = '';
    $config{follow} = 0;
    %released = ();
}

sub profile_loaded {
    $free_attack = undef;  # a goto/refit may explicitly require defensive combat
    $last = 0;
}

sub watch_target {
    my ($name, $v) = @_;
    my $now = time;
    my $ai = AI::action() // '';
    my $i = AI::findAction('follow');
    my $follow = defined $i ? AI::args($i) : {};
    my $route = AI::is(qw(route move)) && AI::args()->{isFollow} ? 1 : 0;
    my $paused = $char->{sitting} ? 'sitting' : AI::inQueue('attack', 'skill_use') ? 'combat' : '';
    my $near = $v->{near};
    my $origin = $char->{pos};
    # Compare successive server origins with the SAME previous goal. A new destination,
    # a replan or the leader returning alone never credits the follower with movement.
    my $trail = $watch{trail} //= {};
    delete $trail->{$_} for grep { $now - $trail->{$_} > RELEASE_S } keys %$trail;
    my $cell = R1Observer::valid_pos($origin) ? join(',', @$origin{qw(x y)}) : undef;
    my $fresh_step = defined $cell && !exists $trail->{$cell} && $watch{from}
        && R1Observer::distance($origin, $watch{from}) > 0;
    $trail->{$cell} = $now if defined $cell;
    my $advanced = $fresh_step && ($watch{route} || ($watch{goal} &&
        R1Observer::distance($origin, $watch{goal}) < R1Observer::distance($watch{from}, $watch{goal})));
    $watch{since} //= $now;
    my $reason = $paused || ($near ? 'near' : $route ? 'following_route' : !$v->{pos} ? 'no_position'
        : !$v->{native_pos} ? 'no_native_position' : 'waiting_for_route');
    if ($near || $paused || $advanced) {
        $reason = 'advanced' if $advanced && !$paused;
        delete $watch{trail} if $near || $paused;
        $watch{since} = $now;
        delete $watch{retried};
    }
    my $elapsed = int($now - $watch{since});
    if ($elapsed >= RELEASE_S) {
        $reason = 'released';
        $released{$name} = $now + COOLDOWN_S;
    } elsif ($elapsed >= RETRY_S && !$watch{retried}) {
        $reason = 'retry_deferred';
        if (AI::isIdle() || $ai eq 'follow' || $route) {
            $watch{retried} = 1;
            AI::dequeue() while AI::is(qw(move route)) && AI::args()->{isFollow};
            AI::clear('follow') if AI::inQueue('follow');
            $reason = 'retry_native';
            if (my $p = $v->{pos}) {
                $char->route($field->baseName, $p->{x}, $p->{y}, noMapRoute => 1, isFollow => 1,
                    maxRouteTime => 15, distFromGoal => 4);
                $reason = 'retry_local';
            }
        }
    }
    if ($now - ($watch{report} // 0) >= 10 || $reason ne ($watch{reason} // '')) {
        R1Log::event(follow_status => {target => $name, map => $field->baseName, ai => $ai,
            reason => $reason, stalled_s => $elapsed, route => $route, following => $follow->{following} ? 1 : 0,
            lost => $follow->{ai_follow_lost} ? 1 : 0, map { $_ => $v->{$_} } qw(distance source age_s hp_age_s native_pos)});
        @watch{qw(report reason)} = ($now, $reason);
    }
    $watch{from} = R1Observer::valid_pos($origin) ? {%$origin} : undef;
    $watch{goal} = $v->{pos} ? {%{$v->{pos}}} : undef;
    $watch{route} = $route;
    return $reason eq 'released';
}

sub tick {
    return if time - $last < POLL_S;
    $last = time;
    return unless $net && $net->getState == Network::IN_GAME && $char && $field;
    my $map = $field->baseName;
    R1Favor::tick();
    my $helping = R1Favor::active();
    my $away = $helping || $char->{dead} || (R1Life->can('active') && R1Life::active()) || $map ne ($config{lockMap} // '')
        || grep { AI::inQueue($_) } qw(buyAuto sellAuto storageAuto);
    my (%available, %views);
    if (!$away && $char->{party} && $char->{party}{joined}) {
        for my $id (keys %{$char->{party}{users} || {}}) {
            my $m = R1Observer::local_member($id) or next;
            my $v = R1Observer::member_view($id);
            my $name = $m->{name};
            next if $v->{dead};
            if ($released{$name}) {
                next if $last < $released{$name} || !$v->{near};
                delete $released{$name};  # require a real reunion before trying again
            }
            $views{$name} = $v;
            $available{$id} = $m;
        }
    }
    my $next = choose($config{r1_follow}, \%available, $field->name, $target);
    stop_follow() if !$helping && $next ne $target;
    if ($next ne '' && watch_target($next, $views{$next})) {
        stop_follow();
        $next = '';
    }
    # Written every tick: a profile reload puts the file's own values back.
    $config{follow} = $next eq '' ? 0 : 1;
    $config{followTarget} = $next;
    # OpenKore follows only while idle, so a follower with monsters around it drifts away fight by fight.
    my $lost_support = ($config{r1_team} // 0) > 0 &&
        ($map ne ($config{lockMap} // '') || R1Observer::party_near() < $config{r1_team});
    if ($helping || $lost_support || ($next ne '' && !$views{$next}{near})) {
        $free_attack = $config{attackAuto} if ($config{attackAuto} // 0) > 1;
        $config{attackAuto} = 1 if defined $free_attack;
    } elsif (defined $free_attack) {
        $config{attackAuto} = $free_attack;
        $free_attack = undef;
    }
    return if $next eq $target;
    $target = $next;
    R1Log::event(follow => {target => $target, map => $map});
}

sub unload {
    R1Favor::finish('interrupted');
    Plugins::delHooks($hooks) if $hooks;
}

1;
