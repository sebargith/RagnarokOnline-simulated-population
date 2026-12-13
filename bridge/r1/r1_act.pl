# R3: social actions on supervisor request (docs/R3_DESIGN.md, piece 2).
# Like r1_reload: the supervisor writes $R1_OBSERVER_DIR/act.request (one JSON object) and
# this plugin takes it by renaming it first, so a request written meanwhile is never lost.
# Only a whitelist runs:
#   say          {"channel": "public"|"party"|"whisper", "to": "<name, whisper only>",
#                 "text": "<= 120 printable chars, never starting with @ or / (no commands)",
#                 "near": "<optional name: send only if that player is in view within NEAR_MAX cells>"}
#   party_create {"name": "<1-23 letters, digits, spaces>"}        (not in a party)
#   party_invite {"to": "<name>"}   (party leader; that player in view within NEAR_MAX cells)
#   party_reply  {"party": "<name>", "accept": true|false}  (the pending invite must be from that party)
#   party_leave  {}
# Each request leaves act_done or act_failed with its id. act_done means sent; the server's answer
# shows up in r1_social's party_state. A hard backstop limits chat to one message every MIN_GAP_S
# and MAX_PER_HOUR per hour, and party actions to one every MIN_GAP_S and PARTY_PER_HOUR.
# profile sets partyAuto 0 (ignore): an invite waits here for the supervisor instead of being refused.
package R1Act;
use strict;
use warnings;
use Time::HiRes qw(time);
use JSON::PP ();
use Globals qw($accountID $char $field $net $messageSender $playersList %incomingParty);
use Plugins;
use Network;
use Misc ();
use Utils ();
use R1Log;

use constant {POLL_S => 1, TEXT_MAX => 120, MIN_GAP_S => 5, MAX_PER_HOUR => 30, PARTY_PER_HOUR => 12,
    NEAR_MAX => 9, INVITE_TTL_S => 60};
my %CHANNEL = (public => 'c', party => 'p', whisper => 'pm');
my %ACTION = (say => \&say, party_create => \&party_create, party_invite => \&party_invite,
    party_reply => \&party_reply, party_leave => \&party_leave);
my $NAME = qr/^[^\x00-\x1f\x7f]{1,23}$/;

my $dir = R1Log::dir();
my ($last, $hooks, %sent, $invite) = (0, undef, (say => [], party => []), undef);

Plugins::register('r1_act', 'R3 whitelisted social actions on supervisor request', \&unload);
$hooks = Plugins::addHooks(['mainLoop_post', \&tick],
    ['party_invite', sub { $invite = {party => $_[1]{partyName} // '', at => time} }]);

sub in_game { $net && $net->getState == Network::IN_GAME && $char && $field }
sub joined { $char->{party} && $char->{party}{joined} }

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
    my $run = $ACTION{$req->{action} // ''} or return fail($id, 'action not allowed', $req);
    my $kind = $req->{action} eq 'say' ? 'say' : 'party';
    my ($error, $send, %detail) = $run->($req);
    $error ||= limit($kind);
    return fail($id, $error, $req) if $error;
    my $ok = eval { $send->(); 1 };
    return fail($id, "send: $@", $req) unless $ok;
    push @{$sent{$kind}}, time;
    R1Log::event(act_done => {id => $id, action => $req->{action}, map => $field->baseName, %detail});
}

sub limit {
    my ($kind) = @_;
    my $list = $sent{$kind};
    @$list = grep { time - $_ < 3600 } @$list;
    return 'rate limit: too soon' if @$list && time - $list->[-1] < MIN_GAP_S;
    return 'rate limit: hourly cap' if @$list >= ($kind eq 'say' ? MAX_PER_HOUR : PARTY_PER_HOUR);
    return '';
}

sub peer_error {
    my ($name) = @_;
    my ($peer) = grep { ($_->{name} // '') eq $name } ($playersList ? @{$playersList->getItems} : ());
    return 'peer not in view' unless $peer;
    return 'peer too far' if Utils::distance($char->{pos_to}, $peer->{pos_to}) > NEAR_MAX;
    return '';
}

sub say {
    my ($req) = @_;
    return 'unknown channel' unless $CHANNEL{$req->{channel} // ''};
    my $text = $req->{text} // '';
    return 'empty text' unless length $text;
    return 'text too long' if length($text) > TEXT_MAX;
    return 'control characters' if $text =~ /[\x00-\x1f\x7f]/;
    return 'commands are not allowed' if $text =~ /^\s*[@\/]/;
    if ($req->{channel} eq 'whisper') {
        my $to = $req->{to} // '';
        return 'whisper needs a name' unless $to =~ $NAME && $to !~ /^\s|\s$/;
    }
    return 'party chat without a party' if $req->{channel} eq 'party' && !joined();
    # Public chat reaches only nearby players: a peer at the edge of the view would not hear it.
    if (defined $req->{near}) { my $error = peer_error($req->{near}); return $error if $error }
    return ('', sub { Misc::sendMessage($messageSender, $CHANNEL{$req->{channel}}, $text, $req->{to}) },
        channel => $req->{channel}, to => $req->{to} // '', text => $text);
}

sub party_create {
    my ($req) = @_;
    my $name = $req->{name} // '';
    return 'bad party name' unless $name =~ /^[A-Za-z0-9][A-Za-z0-9 ]{0,22}$/ && $name !~ /\s$/;
    return 'already in a party' if joined();
    return ('', sub { $messageSender->sendPartyOrganize($name) }, party => $name);
}

sub party_invite {
    my ($req) = @_;
    my $to = $req->{to} // '';
    return 'invite needs a name' unless $to =~ $NAME && $to !~ /^\s|\s$/;
    return 'not in a party' unless joined();
    my $me = $char->{party}{users} && $accountID ? $char->{party}{users}{$accountID} : undef;
    return 'not the party leader' unless $me && $me->{admin};
    return 'already a member' if grep { ($_->{name} // '') eq $to } values %{$char->{party}{users} || {}};
    my $error = peer_error($to);
    return $error if $error;
    return ('', sub { $messageSender->sendPartyJoinRequestByName($to) }, to => $to);
}

sub party_reply {
    my ($req) = @_;
    my $accept = $req->{accept} ? 1 : 0;
    return 'no pending invite' unless %incomingParty && $invite && time - $invite->{at} <= INVITE_TTL_S;
    return 'invite from another party' unless ($req->{party} // '') eq $invite->{party};
    return 'already in a party' if $accept && joined();
    my ($ID, $ack) = @incomingParty{qw(ID ACK)};
    return ('', sub {
        $ack eq '02C7' ? $messageSender->sendPartyJoinRequestByNameReply($ID, $accept)
                       : $messageSender->sendPartyJoin($ID, $accept);
        undef %incomingParty;
        undef $invite;
    }, party => $req->{party}, accept => $accept ? JSON::PP::true : JSON::PP::false);
}

sub party_leave {
    return 'not in a party' unless joined();
    return ('', sub { $messageSender->sendPartyLeave() }, party => $char->{party}{name} // '');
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
