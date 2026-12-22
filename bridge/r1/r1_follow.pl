# R5: stay near a party member, so party skills (OpenKore partySkill, 8 cells) can reach someone.
# OpenKore's own follow does the walking (ai_partyfollow: the positions the server shares inside a party),
# but it stands still while its target is offline or in town. This plugin only sets OpenKore's follow and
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

use constant POLL_S => 2;

R1Log::dir();
my ($last, $target, $hooks) = (0, '');

Plugins::register('r1_follow', 'R1 follow a party member on the same field', \&unload);
$hooks = Plugins::addHooks(['AI_pre', \&tick]);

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

sub tick {
    return if time - $last < POLL_S;
    $last = time;
    return unless $net && $net->getState == Network::IN_GAME && $char && $field;
    my $map = $field->baseName;
    my $away = $char->{dead} || $map ne ($config{lockMap} // '')
        || grep { AI::inQueue($_) } qw(buyAuto sellAuto storageAuto);
    my $next = $away || !$char->{party} || !$char->{party}{joined} ? ''
        : choose($config{r1_follow}, $char->{party}{users}, $map, $target);
    # Written every tick: a profile reload puts the file's own values back.
    $config{follow} = $next eq '' ? 0 : 1;
    $config{followTarget} = $next;
    return if $next eq $target;
    AI::clear('follow') if AI::inQueue('follow');  # it remembers the previous target
    $target = $next;
    R1Log::event(follow => {target => $target, map => $map});
}

sub unload {
    Plugins::delHooks($hooks) if $hooks;
}

1;
