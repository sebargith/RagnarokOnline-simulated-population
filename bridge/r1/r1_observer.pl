# R1 trial: read-only observer for an OpenKore profile running --ai=auto.
# Appends JSON lines to $R1_OBSERVER_DIR/events.jsonl: game events from hooks and a
# compact state sample every few seconds while in game. It never sends packets,
# commands or config changes; OpenKore's own AI owns every action. The sample runs
# on mainLoop_post, not AI_pre: OpenKore calls AI_pre only with --ai=auto, and the
# first-job step runs this observer with --ai=manual.
package R1Observer;
use strict;
use warnings;
use Time::HiRes qw(time);
use Globals qw($char $field $net @ai_seq $accountID $playersList $monstersList);
use Plugins;
use Network;
use AI ();
use R1Log;

use constant {SAMPLE_S => 5, HURT_SHARE => .3};

R1Log::dir();  # fails at load without the events directory
my ($last, $hooks) = (0, undef);
my %engaged;  # monster ID -> time of our first attack_start on it

Plugins::register('r1_observer', 'R1 read-only observer', \&unload);
$hooks = Plugins::addHooks(
    ['mainLoop_post', \&tick],
    ['attack_start', sub { my $id = $_[1]{ID}; $engaged{$id} //= time if defined $id;
        %engaged = map { $_ => $engaged{$_} } grep { time - $engaged{$_} < 600 } keys %engaged }],
    ['target_died', sub { my $m = $_[1]{monster} || {};
        my $start = defined $m->{ID} ? delete $engaged{$m->{ID}} : undef;
        # Per-kill combat facts OpenKore already keeps on the monster (Misc::updateDamageTables).
        event(kill => {name_id => 0 + ($m->{nameID} // 0), name => $m->{name} // '',
            duration_s => defined $start ? 0 + sprintf('%.2f', time - $start) : undef,
            dmg_dealt => 0 + ($m->{dmgFromYou} // 0), hits => 0 + ($m->{numAtkFromYou} // 0),
            misses => 0 + ($m->{missedFromYou} // 0), dmg_taken => 0 + ($m->{dmgToYou} // 0),
            dodged => 0 + ($m->{missedYou} // 0)}) }],
    ['self_died', sub { event(died => sample()) }],
    ['exp_gained', sub { event(exp => level()) }],
    ['base_level_changed', sub { event(level => level()) }],
    ['job_level_changed', sub { event(level => level()) }],
    ['zeny_change', sub { event(zeny => {zeny => 0 + ($_[1]{zeny} // 0), change => 0 + ($_[1]{change} // 0),
        map => map_name(), ai => [queue_view()]}) }],
    ['Network::Receive::map_changed', sub { event(map => {from => $_[1]{oldMap} // '', to => map_name(),
        zeny => zeny()}) }],
    ['npc_talk', sub { event(npc_talk => {name => $_[1]{name} // '', msg => $_[1]{msg} // '', map => map_name(),
        ai => [queue_view()]}) }],
    ['teleport_sent', sub { event(teleport => sample()) }],
    ['disconnected', sub { event(disconnected => {}) }],
    ['in_game', sub { event(in_game => {}) }],
    # Own skill uses (R2 combat skills): the server's skill packet for this character,
    # and the server's refusals (cause 1 = not enough SP).
    ['packet_attack', sub { hurt($_[1], $_[1]{dmg}, 0) }],
    ['packet_skilluse', sub { my $h = $_[1];
        hurt($h, $h->{damage}, $h->{skillID});
        # Healed or blessed by another player.
        if ($accountID && ($h->{targetID} // '') eq $accountID && ($h->{sourceID} // '') ne $accountID
                && ($h->{skillID} // 0) =~ /^(?:28|29|34)$/) {
            my $by = $playersList ? $playersList->getByID($h->{sourceID}) : undef;
            my $name = member_name($h->{sourceID}) // ($by ? $by->{name} : undef);
            event(healed => {by => $name, skill => 0 + $h->{skillID}}) if defined $name && $name ne '';
        }
        return unless defined $h->{sourceID} && $accountID && $h->{sourceID} eq $accountID;
        my $player = defined $h->{targetID} && $h->{targetID} ne $accountID && $playersList
            ? $playersList->getByID($h->{targetID}) : undef;
        my $mob = defined $h->{targetID} && $monstersList ? $monstersList->getByID($h->{targetID}) : undef;
        event(skill => {skill_id => 0 + ($h->{skillID} // 0), damage => 0 + ($h->{damage} // 0),
            self => (defined $h->{targetID} && $h->{targetID} eq $accountID) ? 1 : 0,
            ($player ? (player => member_name($h->{targetID}) // $player->{name} // '?') : ()),
            ($mob ? (mob => 0 + ($mob->{nameID} // 0)) : ()), sp => 0 + ($char->{sp} // 0)}) }],
    ['packet_skillfail', sub { my $h = $_[1];
        event(skill_fail => {skill_id => 0 + ($h->{skillID} // 0), cause => 0 + ($h->{cause} // 0),
            sp => $char ? 0 + ($char->{sp} // 0) : 0}) }],
);

# One big hit by a monster on this character or on a party member in view (agent/lessons.py, agent/callouts.py).
sub hurt {
    my ($h, $damage, $skill) = @_;
    my $max = $char && $char->{hp_max} or return;
    return unless ($damage // 0) >= HURT_SHARE * $max && $accountID && $monstersList
        && defined $h->{sourceID} && defined $h->{targetID};
    my $mob = $monstersList->getByID($h->{sourceID}) or return;
    my $who = $h->{targetID} eq $accountID ? 'me' : member_name($h->{targetID});
    return unless defined $who;
    event(hurt => {mob => 0 + ($mob->{nameID} // 0), damage => 0 + $damage, skill => 0 + ($skill // 0),
        who => $who, hp_max => 0 + $max});
}

# Other party members online on this map (the server's view of the party).
sub party_here { return scalar @{party_names()} }
sub party_names {
    my $users = $char && $char->{party} && $char->{party}{joined} ? $char->{party}{users} || {} : {};
    my $map = map_name();
    return [sort map { $users->{$_}{name} // '?' }
        grep { $_ ne $accountID && $users->{$_}{online} && ($users->{$_}{map} // '') =~ /^\Q$map\E(?:\.gat)?$/ } keys %$users];
}

# A party member's name by account ID: known before the server sends the name of a player just come into view.
sub member_name {
    my ($id) = @_;
    my $users = $char && $char->{party} && $char->{party}{joined} ? $char->{party}{users} : undef;
    return $users && $users->{$id} ? $users->{$id}{name} : undef;
}

sub in_game { $net && $net->getState == Network::IN_GAME && $char && $field }
sub map_name { in_game() ? $field->baseName : '' }
sub zeny { $char ? 0 + ($char->{zeny} // 0) : 0 }
sub queue_view { my $n = $#ai_seq > 5 ? 5 : $#ai_seq; @ai_seq[0 .. $n] }

sub skills {  # learned skills: handle -> level
    my $s = $char->{skills} || {};
    return {map { $_ => 0 + $s->{$_}{lv} } grep { ref $s->{$_} && $s->{$_}{lv} } keys %$s};
}

sub party_hp {  # what the client knows of the online members' HP: name -> [hp, max]; empty until the server tells
    my $users = $char->{party} && $char->{party}{joined} ? $char->{party}{users} || {} : {};
    return {map { ($_->{name} // '?') => [0 + ($_->{hp} // 0), 0 + $_->{hp_max}] }
        grep { $_->{online} && $_->{hp_max} } map { $users->{$_} } grep { $_ ne $accountID } keys %$users};
}

sub level {
    return {} unless $char;
    return {base => 0 + ($char->{lv} // 0), exp => 0 + ($char->{exp} // 0), exp_max => 0 + ($char->{exp_max} // 0),
     job => 0 + ($char->{lv_job} // 0), job_exp => 0 + ($char->{exp_job} // 0),
     job_exp_max => 0 + ($char->{exp_job_max} // 0)}
}

sub sample {
    return {connected => 0} unless in_game();
    my %inventory;
    $inventory{$_->{nameID}} += $_->{amount} for @{$char->inventory->getItems};
    return {connected => 1, map => map_name(), x => 0 + $char->{pos_to}{x}, y => 0 + $char->{pos_to}{y},
     hp => 0 + ($char->{hp} // 0), hp_max => 0 + ($char->{hp_max} // 0),
     sp => 0 + ($char->{sp} // 0), sp_max => 0 + ($char->{sp_max} // 0), party_hp => party_hp(), party_here => party_here(), party_names => party_names(), skills => skills(), dead => $char->{dead} ? 1 : 0,
     sitting => $char->{sitting} ? 1 : 0, zeny => zeny(), weight => 0 + ($char->{weight} // 0),
     weight_max => 0 + ($char->{weight_max} // 0), points_free => 0 + ($char->{points_free} // 0),
     points_skill => 0 + ($char->{points_skill} // 0), job_id => 0 + ($char->{jobID} // 0),
     equipped => [sort { $a <=> $b } map { 0 + $_->{nameID} } grep { $_->{equipped} } @{$char->inventory->getItems}],
     stats => {map { $_ => 0 + ($char->{$_} // 0) } qw(str agi vit int dex luk)},
     level => level(), ai => [queue_view()], inventory => \%inventory}
}

sub tick {
    return if time - $last < SAMPLE_S || !in_game();
    $last = time;
    event(sample => sample());
}

sub event { R1Log::event(@_) }

sub unload {
    Plugins::delHooks($hooks) if $hooks;
}

1;
