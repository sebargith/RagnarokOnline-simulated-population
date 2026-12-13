# R3: social actions on supervisor request (docs/R3_DESIGN.md, piece 2).
# Like r1_reload: the supervisor writes $R1_OBSERVER_DIR/act.request (one JSON object) and
# this plugin takes it by renaming it first, so a request written meanwhile is never lost.
# Only a whitelist runs; S2 enables `say` alone:
#   {"id": "...", "action": "say", "channel": "public"|"party"|"whisper", "to": "<name, whisper only>",
#    "text": "<= 120 printable chars, never starting with @ or / (no commands)",
#    "near": "<optional name: send only if that player is in view within NEAR_MAX cells>"}
# Each request leaves act_done or act_failed with its id. A hard backstop limits sending to
# one message every MIN_GAP_S and MAX_PER_HOUR per hour, whatever the supervisor asks.
package R1Act;
use strict;
use warnings;
use Time::HiRes qw(time);
use JSON::PP ();
use Globals qw($char $field $net $messageSender $playersList);
use Plugins;
use Network;
use Misc ();
use Utils ();
use R1Log;

use constant {POLL_S => 1, TEXT_MAX => 120, MIN_GAP_S => 5, MAX_PER_HOUR => 30, NEAR_MAX => 9};
my %CHANNEL = (public => 'c', party => 'p', whisper => 'pm');

my $dir = R1Log::dir();
my ($last, $hooks, @sent) = (0, undef);

Plugins::register('r1_act', 'R3 whitelisted social actions on supervisor request', \&unload);
$hooks = Plugins::addHooks(['mainLoop_post', \&tick]);

sub in_game { $net && $net->getState == Network::IN_GAME && $char && $field }

sub tick {
    return if time - $last < POLL_S || !in_game();
    $last = time;
    my ($path, $taken) = ("$dir/act.request", "$dir/act.taking");
    return unless -e $path && rename($path, $taken);
    my $raw = do { local $/; open(my $in, '<:raw', $taken) or return; <$in> };
    unlink $taken;
    my $req = eval { JSON::PP->new->utf8->decode($raw // '') };
    my $id = ref $req eq 'HASH' && defined $req->{id} && $req->{id} =~ /^[\w.:-]{1,64}$/ ? $req->{id} : '';
    return fail($id || 'unknown', 'malformed request') unless $id;
    my $error = check($req);
    return fail($id, $error, $req) if $error;
    my $ok = eval { Misc::sendMessage($messageSender, $CHANNEL{$req->{channel}}, $req->{text}, $req->{to}); 1 };
    return fail($id, "send: $@", $req) unless $ok;
    push @sent, time;
    R1Log::event(act_done => {id => $id, action => 'say', channel => $req->{channel}, to => $req->{to} // '',
        text => $req->{text}, map => $field->baseName});
}

sub check {
    my ($req) = @_;
    return 'action not allowed' unless ($req->{action} // '') eq 'say';
    return 'unknown channel' unless $CHANNEL{$req->{channel} // ''};
    my $text = $req->{text} // '';
    return 'empty text' unless length $text;
    return 'text too long' if length($text) > TEXT_MAX;
    return 'control characters' if $text =~ /[\x00-\x1f\x7f]/;
    return 'commands are not allowed' if $text =~ /^\s*[@\/]/;
    if ($req->{channel} eq 'whisper') {
        my $to = $req->{to} // '';
        return 'whisper needs a name' unless $to =~ /^[^\x00-\x1f\x7f]{1,23}$/ && $to !~ /^\s|\s$/;
    }
    return 'party chat without a party' if $req->{channel} eq 'party' && !($char->{party} && $char->{party}{joined});
    if (defined $req->{near}) {
        # Public chat reaches only nearby players: a peer at the edge of the view would not hear it.
        my ($peer) = grep { ($_->{name} // '') eq $req->{near} } ($playersList ? @{$playersList->getItems} : ());
        return 'peer not in view' unless $peer;
        return 'peer too far' if Utils::distance($char->{pos_to}, $peer->{pos_to}) > NEAR_MAX;
    }
    @sent = grep { time - $_ < 3600 } @sent;
    return 'rate limit: too soon' if @sent && time - $sent[-1] < MIN_GAP_S;
    return 'rate limit: hourly cap' if @sent >= MAX_PER_HOUR;
    return '';
}

sub fail {
    my ($id, $error, $req) = @_;
    R1Log::event(act_failed => {id => $id, error => $error, action => ($req && $req->{action}) // ''});
    return;
}

sub unload {
    Plugins::delHooks($hooks) if $hooks;
}

1;
