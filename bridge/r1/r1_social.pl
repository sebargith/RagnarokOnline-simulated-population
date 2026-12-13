# R3 S1: read-only social perception (docs/R3_DESIGN.md, piece 1).
# Appends to $R1_OBSERVER_DIR/events.jsonl only what this bot's own client receives:
#   chat          {channel: public|party|whisper, speaker, text}   (text <= 240 chars)
#   seen          {name, event: appear|leave, map, x, y, lv, job_id}  (players with a resolved name)
#   party_invite  {party}
#   party_change  {event: join|leave, name}
#   party_state   {joined, party, leader, members: [names], online: [names]}  (on change, and once at start)
#   deal_offer    {from}
#   deal_result   {result: complete|cancelled}
# It never sends packets, commands or config changes. Characters hidden by the server
# (the graphical observer with @hide) are never sent to this client, so they never appear here.
package R1Social;
use strict;
use warnings;
use Time::HiRes qw(time);
use JSON::PP ();
use Globals qw($char $field $net $playersList);
use Plugins;
use Network;
use R1Log;

use constant {SCAN_S => 2, TEXT_MAX => 240};

R1Log::dir();  # fails at load without the events directory
my ($last, $hooks) = (0, undef);
my %present;  # player ID -> name, as last reported with a 'seen' appear
my $party_seen;  # last party_state signature

Plugins::register('r1_social', 'R3 read-only social perception', \&unload);
$hooks = Plugins::addHooks(
    ['mainLoop_post', \&scan],
    ['packet_pubMsg', sub { chat(public => $_[1]{MsgUser}, $_[1]{Msg}) }],
    ['packet_partyMsg', sub { chat(party => $_[1]{MsgUser}, $_[1]{Msg}) }],
    ['packet_privMsg', sub { chat(whisper => $_[1]{MsgUser}, $_[1]{Msg}) }],
    ['party_invite', sub { R1Log::event(party_invite => {party => clean($_[1]{partyName})}) }],
    ['packet/party_join', sub { change(join => $_[1]{user}) }],
    ['packet/party_leave', sub { change(leave => $_[1]{name}) }],
    ['incoming_deal', sub { R1Log::event(deal_offer => {from => clean($_[1]{name})}) }],
    ['complete_deal', sub { R1Log::event(deal_result => {result => 'complete'}) }],
    ['cancelled_deal', sub { R1Log::event(deal_result => {result => 'cancelled'}) }],
    ['Network::Receive::map_changed', sub { %present = () }],
    ['disconnected', sub { %present = (); undef $party_seen }],
);

sub in_game { $net && $net->getState == Network::IN_GAME && $char && $field }

sub clean {
    my ($text) = @_;
    $text = '' unless defined $text;
    $text =~ s/[\x00-\x1f\x7f]+/ /g;
    $text =~ s/^\s+|\s+$//g;
    return length($text) > TEXT_MAX ? substr($text, 0, TEXT_MAX) : $text;
}

# The server repeats a join in several packets: report each change once.
my %changed;
sub change {
    my ($event, $name) = @_;
    $name = clean($name);
    my $key = "$event:$name";
    return if $changed{$key} && time - $changed{$key} < 10;
    $changed{$key} = time;
    R1Log::event(party_change => {event => $event, name => $name});
}

sub chat {
    my ($channel, $speaker, $text) = @_;
    R1Log::event(chat => {channel => $channel, speaker => clean($speaker), text => clean($text),
        map => in_game() ? $field->baseName : ''});
}

# Players enter the list before their name arrives (a separate packet), so presence is
# polled: a player is reported once its name is known, and as gone when it leaves the list.
sub scan {
    return if time - $last < SCAN_S || !in_game() || !$playersList;
    $last = time;
    party();
    my %now;
    for my $player (@{$playersList->getItems}) {
        my $name = $player->{name};
        next if !defined $name || $name eq '' || $name =~ /^Unknown(?: #\d+)?$/;
        $now{$player->{ID}} = $player;
        next if exists $present{$player->{ID}};
        $present{$player->{ID}} = $name;
        seen(appear => $name, $player);
    }
    for my $id (grep { !$now{$_} } keys %present) {
        seen(leave => delete $present{$id});
    }
}

# The server's own view of the party (OpenKore fills $char->{party} from its packets).
sub party {
    my $party = $char->{party} && $char->{party}{joined} ? $char->{party} : undef;
    my @users = $party ? grep { defined $_->{name} && $_->{name} ne '' } values %{$party->{users} || {}} : ();
    my %state = (joined => $party ? JSON::PP::true : JSON::PP::false, party => clean($party ? $party->{name} : ''),
        leader => join('', map { clean($_->{name}) } grep { $_->{admin} } @users),
        members => [sort map { clean($_->{name}) } @users],
        online => [sort map { clean($_->{name}) } grep { $_->{online} } @users]);
    my $sig = join('|', @state{qw(party leader)}, @{$state{members}}, '/', @{$state{online}});
    return if defined $party_seen && $party_seen eq $sig;
    $party_seen = $sig;
    R1Log::event(party_state => \%state);
}

sub seen {
    my ($event, $name, $player) = @_;
    my %where = $player ? (x => 0 + ($player->{pos_to}{x} // 0), y => 0 + ($player->{pos_to}{y} // 0),
        lv => 0 + ($player->{lv} // 0), job_id => 0 + ($player->{jobID} // 0)) : ();
    R1Log::event(seen => {event => $event, name => clean($name), map => in_game() ? $field->baseName : '', %where});
}

sub unload {
    Plugins::delHooks($hooks) if $hooks;
}

1;
