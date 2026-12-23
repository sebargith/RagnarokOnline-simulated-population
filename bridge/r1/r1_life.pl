# A pause from hunting (agent/life.py): walk to one or more places, sit there for a while, then go back to the hunt.
# It only uses OpenKore's own route, sit and stand; while a pause lasts, the walk back to lockMap and the random walk
# are held. Started and ended by r1_act ('outing', 'resume'). Being attacked or dying ends it. Events: life
# {phase: start|arrived|end, why}.
package R1Life;
use strict;
use warnings;
use Time::HiRes qw(time);
use Globals qw($char $field $net);
use Plugins;
use Network;
use AI ();
use Commands ();
use Utils ();
use R1Log;

use constant {POLL_S => 1, TRAVEL_S => 900, SIT_TRIES => 4, STOPS_MAX => 4, SECONDS_MAX => 1800};
R1Log::dir();
my ($last, $hooks, $out) = (0, undef, undef);

Plugins::register('r1_life', 'R1 pauses from hunting', \&unload);
$hooks = Plugins::addHooks(['AI_pre', \&tick],
    ['AI/lockMap', sub { $_[1]{return} = 1 if $out }],
    ['ai_processRandomWalk', sub { $_[1]{return} = 1 if $out }]);

sub active { $out ? 1 : 0 }

# The validated stops of a request, or an error text.
sub stops {
    my ($list) = @_;
    return 'no stops' unless ref $list eq 'ARRAY' && @$list && @$list <= STOPS_MAX;
    my @stops;
    for my $s (@$list) {
        return 'bad stop' unless ref $s eq 'HASH' && ($s->{seconds} // '') =~ /^\d+$/ && $s->{seconds} <= SECONDS_MAX;
        return 'bad place' unless $s->{here} || (($s->{map} // '') =~ /^[a-z0-9_]{3,16}$/
            && ($s->{x} // '') =~ /^\d{1,3}$/ && ($s->{y} // '') =~ /^\d{1,3}$/);
        push @stops, {map { $_ => $s->{$_} } qw(here map x y sit seconds)};
    }
    return \@stops;
}

sub start {
    my ($stops, $sell) = @_;
    AI::clear(qw(move route mapRoute follow items_take take items_gather sitAuto));
    $out = {stops => $stops, started => time};
    if ($sell && AI::ai_sellAutoCheck()) {
        AI::queue('sellAuto');
        Plugins::callHook('AI_sell_auto_queued');
    }
    R1Log::event(life => {phase => 'start', map => $field->baseName});
}

sub finish {
    my ($why) = @_;
    return unless $out;
    undef $out;
    AI::clear(qw(move route mapRoute));
    Commands::run('stand') if $char && $char->{sitting};
    R1Log::event(life => {phase => 'end', why => $why, map => $field ? $field->baseName : ''});
}

sub tick {
    return unless $out && time - $last >= POLL_S;
    $last = time;
    return unless $net && $net->getState == Network::IN_GAME && $char && $field;
    return finish('dead') if $char->{dead};
    my $s = $out->{stops}[0] or return finish('time');
    if (grep { AI::inQueue($_) } qw(buyAuto sellAuto storageAuto)) {
        delete $s->{at};  # a shop trip meanwhile: come back to the place afterwards
        return;
    }
    if (!$s->{at}) {
        if ($s->{here} || ($field->baseName eq $s->{map} && Utils::distance($char->{pos_to}, $s) <= 1)) {
            return if AI::inQueue('attack');
            @$s{qw(at tries tried)} = (time, 0, 0);
            AI::clear(qw(move route mapRoute));
            R1Log::event(life => {phase => 'arrived', map => $field->baseName});
        } elsif (time - $out->{started} > TRAVEL_S) {
            return finish('lost');
        } elsif (!grep { AI::inQueue($_) } qw(route mapRoute move attack)) {
            $char->route($s->{map}, $s->{x}, $s->{y}, attackOnRoute => 1, noSitAuto => 1);
            return;
        } else {
            return;
        }
    }
    if (time - $s->{at} >= $s->{seconds}) {
        shift @{$out->{stops}};
        return finish('time') unless @{$out->{stops}};
        Commands::run('stand') if $char->{sitting};
        return;
    }
    return if !$s->{sit} || $char->{sitting};
    return finish('attacked') if AI::inQueue('attack');
    return if time - $s->{tried} < 5;
    return finish('cannot sit') if $s->{tries}++ >= SIT_TRIES;
    $s->{tried} = time;
    Commands::run('sit');
}

sub unload {
    Plugins::delHooks($hooks) if $hooks;
}

1;
