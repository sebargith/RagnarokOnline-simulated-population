# R3: social actions on supervisor request (docs/R3_DESIGN.md, piece 2).
# Like r1_reload: the supervisor writes $R1_OBSERVER_DIR/act.request (one JSON object) and
# this plugin takes it by renaming it first, so a request written meanwhile is never lost.
# Only a whitelist runs:
#   say          {"channel": "public"|"party"|"whisper", "to": "<name, whisper only>",
#                 "text": "<= 120 printable chars, never starting with @ or / (no commands)",
#                 "near": "<optional name: send only if that player is in view within NEAR_MAX cells>"}
#   party_create {"name": "<1-23 letters, digits, spaces>"}        (not in a party)
#   party_invite {"to": "<name>"}   (party leader; the server finds the player by name, at any distance)
#   party_reply  {"party": "<name>", "accept": true|false}  (the pending invite must be from that party)
#   party_leave  {}
#   outing       {"stops": [...], "sell": 0|1}  a pause: walk, sit, come back (r1_life.pl)
#   resume       {}  end the pause now
#   emote        {"emote": <id>}
#   town         {}  start OpenKore's own sell/buy trip now (the party goes to town together)
#   deal_give    {"to": "<name>", "item": <id>, "amount": 1-3, "zeny": 0..ZENY_MAX}
#                give a consumable: a gift with zeny 0, else a sale paid with exactly that zeny (E5)
#   deal_expect  {"from": "<name>", "item": <id>, "amount": 1-3, "zeny": 0..ZENY_MAX}
#                receive exactly that item and amount, paying exactly that zeny
# A deal is one bounded exchange run here, step by step on the server's answers: both sides stop
# hunting (AI manual), the giver walks within TRADE_RANGE of the receiver, requests the deal, adds the
# item and finalizes; the receiver accepts only the expected peer, finalizes only if the offer is
# exactly the expected item and amount with no zeny, and cancels otherwise. Either side gives up after
# DEAL_TTL_S, or below half HP. act_done/act_failed comes at the end with the item counts this client
# saw before and after, for the supervisor to reconcile with the server's saved inventory.
# An unexpected incoming deal is refused after INCOMING_GRACE_S.
# Each request leaves act_done or act_failed with its id. act_done means sent; the server's answer
# shows up in r1_social's party_state. A hard backstop limits chat to one message every MIN_GAP_S
# and MAX_PER_HOUR per hour, and party actions to one every MIN_GAP_S and PARTY_PER_HOUR.
# profile sets partyAuto 0 (ignore): an invite waits here for the supervisor instead of being refused.
package R1Act;
use strict;
use warnings;
use Time::HiRes qw(time);
use JSON::PP ();
use Globals qw(%config $accountID $char $field $net $messageSender $playersList %incomingParty %incomingDeal %currentDeal
    %outgoingDeal);
use Plugins;
use Network;
use Misc ();
use AI ();
use Utils ();
use R1Log;
use R1Favor ();

use constant {POLL_S => 1, TEXT_MAX => 120, MIN_GAP_S => 3, MAX_PER_HOUR => 240, PARTY_PER_HOUR => 12, TOWN_PER_HOUR => 12, EMOTE_PER_HOUR => 40, EMOTE_MAX => 40,
    NEAR_MAX => 9, INVITE_TTL_S => 60, DEAL_PER_HOUR => 6, DEAL_TTL_S => 75, TRADE_RANGE => 2, AMOUNT_MAX => 3,
    INCOMING_GRACE_S => 10, SETTLE_S => 3, ZENY_MAX => 1000};
# Consumables only (never gear): potions, herbs, fruit, wings.
my %GIFT = map { $_ => 1 } (501 .. 507, 510 .. 516, 601, 602);
my %CHANNEL = (public => 'c', party => 'p', whisper => 'pm');
my %ACTION = (say => \&say, party_create => \&party_create, party_invite => \&party_invite,
    party_reply => \&party_reply, party_leave => \&party_leave, deal_give => \&deal_give,
    deal_expect => \&deal_expect, town => \&town, outing => \&outing, resume => \&resume, emote => \&emote,
    favor => \&favor);
my $NAME = qr/^[^\x00-\x1f\x7f]{1,23}$/;

my $dir = R1Log::dir();
my ($last, $hooks, $invite) = (0, undef, undef);
my %sent = (say => [], party => [], deal => [], town => [], emote => [], favor => []);
my ($deal, $incoming_at);  # the one deal in progress; when an unexpected request arrived

Plugins::register('r1_act', 'R3 whitelisted social actions on supervisor request', \&unload);
$hooks = Plugins::addHooks(['mainLoop_post', \&tick], ['mainLoop_post', \&deal_tick],
    ['party_invite', sub { $invite = {party => $_[1]{partyName} // '', at => time} }],
    ['incoming_deal', sub { $incoming_at = time }],
    ['engaged_deal', sub { $deal->{engaged} = time if $deal }],
    ['complete_deal', sub { if ($deal) { $deal->{complete} = time } }],
    ['cancelled_deal', sub { deal_end(0, 'cancelled by the server or the peer') if $deal && !$deal->{complete} }]);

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
    my $kind = $req->{action} eq 'say' ? 'say' : $req->{action} =~ /^deal_/ ? 'deal' : $req->{action} =~ /^(?:town|outing|resume)$/ ? 'town' : $req->{action} eq 'emote' ? 'emote'
        : $req->{action} eq 'favor' ? 'favor' : 'party';
    my $cancel = $kind eq 'favor' && ($req->{kind} // '') eq 'stop';
    my ($error, $send, %detail) = $run->($req);
    $error ||= limit($kind) unless $cancel;
    return fail($id, $error, $req) if $error;
    my $ok = eval { $send->(); 1 };
    return fail($id, "send: $@", $req) unless $ok;
    push @{$sent{$kind}}, time unless $cancel;
    return if $kind eq 'deal';  # reported when the exchange ends (deal_end)
    R1Log::event(act_done => {id => $id, action => $req->{action}, map => $field->baseName, %detail});
}

sub limit {
    my ($kind) = @_;
    my $list = $sent{$kind};
    @$list = grep { time - $_ < 3600 } @$list;
    return 'rate limit: too soon' if @$list && time - $list->[-1] < MIN_GAP_S;
    return 'rate limit: hourly cap' if @$list >= ($kind eq 'say' ? MAX_PER_HOUR : $kind eq 'favor' ? 30 : $kind eq 'deal' ? DEAL_PER_HOUR
        : $kind eq 'town' ? TOWN_PER_HOUR : $kind eq 'emote' ? EMOTE_PER_HOUR : PARTY_PER_HOUR);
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
    return 'party changed' if $req->{channel} eq 'party' && defined $req->{party}
        && ($char->{party}{name} // '') ne $req->{party};
    # Public chat reaches only nearby players: a peer at the edge of the view would not hear it.
    if (defined $req->{near}) { my $error = peer_error($req->{near}); return $error if $error }
    return ('', sub { Misc::sendMessage($messageSender, $CHANNEL{$req->{channel}}, $text, $req->{to}) },
        channel => $req->{channel}, to => $req->{to} // '', text => $req->{channel} eq 'whisper' ? '' : $text);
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

# Why no trip or pause can start now, or ''.
sub cannot_leave {
    return 'not on the hunt field' unless $field->baseName eq ($config{lockMap} // '');
    return 'dead' if $char->{dead};
    return 'deal in progress' if $deal;
    return 'helping a player' if R1Favor::active();
    return 'already on a trip' if (R1Life->can('active') && R1Life::active())
        || grep { AI::inQueue($_) } qw(buyAuto sellAuto storageAuto);
    return 'busy fighting' if AI::inQueue('attack');
    return '';
}

sub favor {
    my ($r) = @_;
    return 'follow unavailable' unless R1Follow->can('stop_follow') && R1Observer->can('current_pos');
    return 'busy' if ($r->{kind} // '') ne 'stop' && ($deal || %currentDeal || %outgoingDeal
        || (R1Life->can('active') && R1Life::active()));
    return R1Favor::prepare($r);
}

sub outing {
    my ($req) = @_;
    return 'pauses not loaded' unless R1Life->can('start');
    my $stops = R1Life::stops($req->{stops});
    return $stops unless ref $stops;
    my $error = cannot_leave();
    return $error if $error;
    return ('', sub { R1Life::start($stops, $req->{sell}) });
}

sub resume {
    return 'no pause' unless R1Life->can('active') && R1Life::active();
    return ('', sub { R1Life::finish('asked') });
}

sub emote {
    my ($req) = @_;
    my $n = $req->{emote} // '';
    return 'bad emote' unless $n =~ /^\d{1,2}$/ && $n <= EMOTE_MAX;
    return 'dead' if $char->{dead};
    return ('', sub { $messageSender->sendEmotion(0 + $n) }, emote => 0 + $n);
}

# The same steps as AI::shouldStartAutoSell, without its weight condition; buyAuto follows by itself.
sub town {
    return 'no sell trip in the profile' unless $config{sellAuto} && ($config{sellAuto_npc} // '') ne '';
    my $error = cannot_leave();
    return $error if $error;
    return ('', sub { AI::StorageSellBuy_aiClear(); AI::queue('sellAuto'); Plugins::callHook('AI_sell_auto_queued') });
}

# -- deals
sub count_of {
    my ($item) = @_;
    my $n = 0;
    $n += $_->{amount} for grep { $_->{nameID} == $item && !$_->{equipped} } @{$char->inventory->getItems};
    return $n;
}

sub player_named {
    my ($name) = @_;
    my ($p) = grep { ($_->{name} // '') eq $name } ($playersList ? @{$playersList->getItems} : ());
    return $p;
}

sub deal_check {
    my ($req, $peer_key) = @_;
    return 'helping a player' if R1Favor::active();
    my $peer = $req->{$peer_key} // '';
    return 'deal needs a name' unless $peer =~ $NAME && $peer !~ /^\s|\s$/;
    my ($item, $amount) = ($req->{item} // 0, $req->{amount} // 0);
    return 'item not giftable' unless $item =~ /^\d+$/ && $GIFT{$item};
    return 'bad amount' unless $amount =~ /^\d+$/ && $amount >= 1 && $amount <= AMOUNT_MAX;
    my $zeny = $req->{zeny} // 0;
    return 'bad zeny' unless $zeny =~ /^\d+$/ && $zeny <= ZENY_MAX;
    return 'deal in progress' if $deal || %currentDeal || %outgoingDeal;
    return 'low hp' if $char->{hp_max} && $char->{hp} * 2 < $char->{hp_max};
    return peer_error($peer);
}

sub deal_start {
    my ($req, $role, $peer) = @_;
    $deal = {id => $req->{id}, role => $role, peer => $peer, item => 0 + $req->{item}, amount => 0 + $req->{amount},
        zeny => 0 + ($req->{zeny} // 0), started => time, before => count_of($req->{item}),
        zeny_before => 0 + ($char->{zeny} // 0)};
    AI::clear(qw(attack route move mapRoute sitAuto sitting items_take take));
    AI::state(AI::MANUAL);  # stop hunting for the exchange; deal_end restores AUTO
}

sub deal_give {
    my ($req) = @_;
    my $error = deal_check($req, 'to');
    return $error if $error;
    return 'not enough items' if count_of($req->{item}) < $req->{amount};
    return ('', sub { deal_start($req, give => $req->{to}) });
}

sub deal_expect {
    my ($req) = @_;
    my $error = deal_check($req, 'from');
    return $error if $error;
    return 'not enough zeny' if ($req->{zeny} // 0) > ($char->{zeny} // 0);
    return ('', sub { deal_start($req, receive => $req->{from}) });
}

sub deal_end {
    my ($ok, $error) = @_;
    my $d = $deal or return;
    undef $deal;
    if (%currentDeal || %outgoingDeal) { eval { $messageSender->sendCurrentDealCancel() } }
    AI::state(AI::AUTO);
    my %detail = (action => "deal_$d->{role}", peer => $d->{peer}, item => $d->{item}, amount => $d->{amount},
        zeny => $d->{zeny}, before => $d->{before}, after => count_of($d->{item}), zeny_before => $d->{zeny_before},
        commit_attempted => $d->{commit_attempted} ? 1 : 0,
        zeny_after => 0 + ($char->{zeny} // 0), seconds => sprintf('%.1f', time - $d->{started}) + 0);
    return R1Log::event(act_done => {id => $d->{id}, result => 'complete', map => $field->baseName, %detail}) if $ok;
    R1Log::event(act_failed => {id => $d->{id}, error => $error, %detail});
}

# One step per main loop pass, driven by the deal state OpenKore keeps from the server's packets.
sub deal_tick {
    return unless in_game();
    if (%incomingDeal && !($deal && $deal->{role} eq 'receive' && ($incomingDeal{name} // '') eq $deal->{peer})) {
        $incoming_at //= time;
        if (time - $incoming_at > INCOMING_GRACE_S) {  # nobody expects it: refuse
            eval { $messageSender->sendDealReply(4) };
            undef %incomingDeal;
            undef $incoming_at;
        }
    }
    my $d = $deal or return;
    if ($d->{complete}) {  # let the inventory packets land before counting
        return deal_end(1) if time - $d->{complete} >= SETTLE_S;
        return;
    }
    return deal_end(0, 'timeout') if time - $d->{started} > DEAL_TTL_S;
    return deal_end(0, 'low hp') if $char->{hp_max} && $char->{hp} * 2 < $char->{hp_max};
    return if time - ($d->{step} // 0) < 1;
    $d->{step} = time;
    if (%currentDeal) {
        return deal_end(0, 'deal with someone else') if ($currentDeal{name} // '') ne $d->{peer};
        my %other = map { $_ => $currentDeal{other}{$_}{amount} } keys %{$currentDeal{other} || {}};
        if ($d->{role} eq 'give') {
            # The peer adds no items, and zeny only as the agreed price (0 for a gift). Add the items once,
            # finalize, then trade only once the peer has finalized exactly the price.
            return deal_end(0, 'peer added items') if %other;
            return deal_end(0, 'peer zeny does not match') if ($currentDeal{other_zeny} // 0) > $d->{zeny}
                || ($currentDeal{other_finalize} && ($currentDeal{other_zeny} // 0) != $d->{zeny});
            if (!$d->{added}) {
                my $left = $d->{amount};
                for my $item (grep { $_->{nameID} == $d->{item} && !$_->{equipped} } @{$char->inventory->getItems}) {
                    my $n = $item->{amount} < $left ? $item->{amount} : $left;
                    Misc::dealAddItem($item, $n);
                    $left -= $n;
                    last unless $left;
                }
                $d->{added} = time;
            } elsif (!$currentDeal{you_finalize} && time - $d->{added} >= 1) {
                $messageSender->sendDealAddItem(pack('v', 0), 0);
                $messageSender->sendDealFinalize();
            } elsif ($currentDeal{you_finalize} && $currentDeal{other_finalize} && !$currentDeal{final}) {
                $d->{commit_attempted} = 1;
                $messageSender->sendDealTrade();
                $currentDeal{final} = 1;
            }
        } else {
            return unless $currentDeal{other_finalize};
            my $exact = keys(%other) == 1 && ($other{$d->{item}} // 0) == $d->{amount} && !$currentDeal{other_zeny}
                && !$currentDeal{you_items};
            return deal_end(0, 'offer does not match') unless $exact;
            if (!$currentDeal{you_finalize}) {
                $currentDeal{you_zeny} = $d->{zeny};  # the price, paid only against the exact offer
                $messageSender->sendDealAddItem(pack('v', 0), $d->{zeny});
                $messageSender->sendDealFinalize();
            } elsif (!$currentDeal{final}) {
                $d->{commit_attempted} = 1;
                $messageSender->sendDealTrade();
                $currentDeal{final} = 1;
            }
        }
        return;
    }
    if ($d->{role} eq 'receive') {
        if (%incomingDeal && ($incomingDeal{name} // '') eq $d->{peer}) {
            $messageSender->sendDealReply(3);
            undef $incoming_at;
        }
        return;
    }
    return if %outgoingDeal && time - ($d->{requested} // 0) < 5;  # waiting for the answer
    my $peer = player_named($d->{peer}) or return deal_end(0, 'peer not in view');
    if (Utils::distance($char->{pos_to}, $peer->{pos_to}) > TRADE_RANGE) {
        $char->route($field->baseName, $peer->{pos_to}{x}, $peer->{pos_to}{y}, distFromGoal => 1,
            attackOnRoute => 0, noSitAuto => 1) unless AI::is('route');
        return;
    }
    AI::clear(qw(route move));
    undef %outgoingDeal;
    Misc::deal($peer);
    $d->{requested} = time;
}

sub fail {
    my ($id, $error, $req) = @_;
    R1Log::event(act_failed => {id => $id, error => $error, action => ($req && $req->{action}) // ''});
    return;
}

sub unload {
    AI::state(AI::AUTO) if $deal;
    Plugins::delHooks($hooks) if $hooks;
}

1;
