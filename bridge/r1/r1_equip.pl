# R1: wear the gear plan (docs/PROGRESSION_ECONOMY.md E2, agent/gear_plan.py).
# config.txt carries one key per slot, r1_equip_<slot> <item id>, written by
# scripts/build_r1_profile.py and refreshed by r1_reload. OpenKore's own equipAuto
# cannot be used for this: its gate (Actor::Item::scanConfigAndCheck) reads a
# number as an inventory index, and names come from the Korean kRO table. This
# plugin picks an unworn copy of the item and calls OpenKore's own
# Actor::Item::equipInSlot, which sends the equip request (CZ_REQ_WEAR_EQUIP); the
# server may still refuse it. Only when idle, routing or fighting (as equipAuto),
# never during NPC, shop or storage steps. Each request is an equip_requested event
# (the next observer sample's equipped list confirms it); a slot:item the server
# keeps refusing is given up after MAX_TRIES (equip_gave_up) until the plan changes.
package R1Equip;
use strict;
use warnings;
use Time::HiRes qw(time);
use Globals qw($char $field $net %config %equipSlot_rlut);
use Plugins;
use Network;
use AI ();
use Actor::Item;
use R1Log;

use constant {POLL_S => 2, RETRY_S => 30, MAX_TRIES => 5};

R1Log::dir();
my ($last, %tries, $hooks) = (0);

Plugins::register('r1_equip', 'R1 wear the gear plan by item id', \&unload);
$hooks = Plugins::addHooks(['AI_pre', \&tick]);

sub tick {
    return if time - $last < POLL_S;
    $last = time;
    return unless $net && $net->getState == Network::IN_GAME && $char && $field && !$char->{dead};
    return unless $char->inventory->isReady && $char->{equipment};
    return unless AI::isIdle || AI::is(qw(route mapRoute follow attack sitAuto items_take take));
    my (%asked, %planned, %used);
    for my $slot (sort keys %equipSlot_rlut) {
        my $id = $config{"r1_equip_$slot"} // '';
        next unless $id =~ /^\d+$/;
        my $key = "$slot:$id";
        $planned{$key} = 1;
        my $worn = $char->{equipment}{$slot};
        if ($worn && $worn->{nameID} == $id) {  # done: a later refusal starts over
            delete $tries{$key};
            next;
        }
        # An identified copy not already worn in another slot (two of the same item).
        my ($item) = grep { $_->{nameID} == $id && $_->{identified} && !$_->{equipped} && !$used{$_->{binID}} }
            @{$char->inventory->getItems}
            or next;
        my $t = $tries{$key} //= {n => 0, at => 0};
        next if $t->{n} >= MAX_TRIES || time - $t->{at} < RETRY_S;
        $t->{n}++;
        $t->{at} = time;
        next if $item->equipInSlot($slot);  # refused locally (wrong slot or already worn)
        $used{$item->{binID}} = 1;  # this copy is on its way to this slot
        $asked{$slot} = 0 + $id;
        R1Log::event(equip_gave_up => {slot => $slot, item => 0 + $id, tries => $t->{n}, map => $field->baseName})
            if $t->{n} >= MAX_TRIES;
    }
    delete $tries{$_} for grep { !$planned{$_} } keys %tries;  # a new plan gets fresh tries
    R1Log::event(equip_requested => {items => \%asked, map => $field->baseName}) if %asked;
}

sub unload {
    Plugins::delHooks($hooks) if $hooks;
}

1;
