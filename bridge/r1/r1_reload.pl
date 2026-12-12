# R1: the single sync point for policy refits. When the supervisor writes
# $R1_OBSERVER_DIR/reload.request (one request id), reload this profile's four
# generated control files with OpenKore's own reload and record the result as an
# event. It sends no packets and runs no console commands. The request is taken by
# renaming it first, so a request the supervisor writes meanwhile is never lost.
# Polled on mainLoop_post, so a request is applied even while not in game.
package R1Reload;
use strict;
use warnings;
use Time::HiRes qw(time);
use Globals qw(%config);
use Plugins;
use Misc ();
use R1Log;

use constant POLL_S => 2;
use constant FILES => 'config\.txt$|mon_control\.txt$|items_control\.txt$|routeweights\.txt$';

my $dir = R1Log::dir();
my ($last, $hooks) = (0, undef);

Plugins::register('r1_reload', 'R1 profile reload on supervisor request', \&unload);
$hooks = Plugins::addHooks(['mainLoop_post', \&tick]);

sub tick {
    return if time - $last < POLL_S;
    $last = time;
    my ($path, $taken) = ("$dir/reload.request", "$dir/reload.taking");
    return unless -e $path && rename($path, $taken);
    open(my $in, '<', $taken) or return;
    my $id = <$in> // '';
    close $in;
    unlink $taken;
    $id =~ s/\s+//g;
    return unless length $id;  # never answer a request without its id
    my $ok = eval { Misc::parseReload(FILES); 1 };
    R1Log::event(reloaded => {id => $id, ok => $ok ? 1 : 0, error => $ok ? '' : "$@",
        lockMap => $config{lockMap} // '', sell_weight => 0 + ($config{itemsMaxWeight_sellOrStore} // 0)});
}

sub unload {
    Plugins::delHooks($hooks) if $hooks;
}

1;
