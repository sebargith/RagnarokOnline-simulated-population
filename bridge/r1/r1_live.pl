# R1 live view: a read-only snapshot of what the character sees, for the panel's game view.
# While a viewer asks for it (the panel touches $R1_OBSERVER_DIR/live.want), every
# FRAME_S it replaces $R1_OBSERVER_DIR/live.json with the character's interpolated
# position, its planned route, and the monsters, players, NPCs and portals OpenKore
# knows on the current map. With no viewer it only checks one file's age per second.
# It never sends packets, commands or config changes, and writes nothing to events.jsonl.
package R1Live;
use strict;
use warnings;
use JSON::PP;
use Time::HiRes qw(time);
use Globals qw($char $field $net @ai_seq @ai_seq_args $monstersList $playersList $npcsList $portalsList);
use Plugins;
use Network;
use Utils qw(calcPosition);
use R1Log;

use constant {FRAME_S => 0.2, WANT_CHECK_S => 1, WANT_FRESH_S => 15, MAX_ROUTE => 300, MAX_ACTORS => 80};

my $json = JSON::PP->new->utf8->canonical;
my ($last, $checked, $wanted, $hooks) = (0, 0, 0, undef);

Plugins::register('r1_live', 'R1 read-only live snapshot for the panel', \&unload);
$hooks = Plugins::addHooks(['mainLoop_post', \&tick]);

sub in_game { $net && $net->getState == Network::IN_GAME && $char && $field }

sub wanted {
    return $wanted if time - $checked < WANT_CHECK_S;
    $checked = time;
    my $mtime = (stat(R1Log::dir() . '/live.want'))[9];
    return $wanted = defined $mtime && time - $mtime < WANT_FRESH_S;
}

sub pos_of {
    my ($actor) = @_;
    my $p = eval { calcPosition($actor, 0, 1) } || $actor->{pos_to} || $actor->{pos} || {};
    return [0 + sprintf('%.2f', $p->{x} // 0), 0 + sprintf('%.2f', $p->{y} // 0)];
}

sub to_of { my $p = $_[0]{pos_to} || {}; [0 + ($p->{x} // 0), 0 + ($p->{y} // 0)] }

# The active Task::Route, directly queued or as a subtask of mapRoute. Read-only: the
# walk uses its own variable, never the loop alias, so OpenKore's queue is untouched.
sub route {
    for my $queued (@ai_seq_args) {
        my $task = $queued;
        for (1 .. 4) {
            last unless ref $task && eval { $task->isa('Task') };
            if ($task->isa('Task::Route')) {
                my @steps = @{$task->{solution} || []};
                @steps = @steps[0 .. MAX_ROUTE - 1] if @steps > MAX_ROUTE;
                my $dest = $task->{dest} || {};
                return {dest => [0 + ($dest->{pos}{x} // 0), 0 + ($dest->{pos}{y} // 0)],
                        dest_map => eval { $dest->{map}->baseName } // '',
                        steps => [map { [0 + $_->{x}, 0 + $_->{y}] } @steps]};
            }
            $task = $task->{ST_subtask};
        }
    }
    return undef;
}

sub target_id {
    for my $i (0 .. $#ai_seq) {
        next unless $ai_seq[$i] eq 'attack' && ref $ai_seq_args[$i] eq 'HASH';
        my $id = $ai_seq_args[$i]->{ID};
        return defined $id ? unpack('H*', $id) : undef;
    }
    return undef;
}

sub actors {
    my ($list, $fields) = @_;
    return [] unless $list;
    my @out;
    for my $a (@{$list->getItems}) {
        last if @out >= MAX_ACTORS;
        next if $a->{dead};
        push @out, {id => unpack('H*', $a->{ID} // ''), name => $a->{name} // '', at => pos_of($a),
                    to => to_of($a), $fields ? $fields->($a) : ()};
    }
    return \@out;
}

sub snapshot {
    my $route = route();
    my $max = $#ai_seq > 5 ? 5 : $#ai_seq;
    return {t => 0 + sprintf('%.3f', time), map => $field->baseName,
     char => {name => $char->{name} // '', at => pos_of($char), to => to_of($char),
              speed => 0 + ($char->{walk_speed} || 0.15), hp => 0 + ($char->{hp} // 0),
              hp_max => 0 + ($char->{hp_max} // 0), sp => 0 + ($char->{sp} // 0), sp_max => 0 + ($char->{sp_max} // 0),
              base => 0 + ($char->{lv} // 0), job => 0 + ($char->{lv_job} // 0), job_id => 0 + ($char->{jobID} // 0),
              dead => $char->{dead} ? 1 : 0, sitting => $char->{sitting} ? 1 : 0},
     ai => [@ai_seq[0 .. $max]], target => target_id(), route => $route,
     monsters => actors($monstersList, sub { (name_id => 0 + ($_[0]{nameID} // 0),
         aggressive => ($_[0]{dmgToYou} || $_[0]{missedYou}) ? 1 : 0) }),
     players => actors($playersList, sub { (job_id => 0 + ($_[0]{jobID} // 0), lv => 0 + ($_[0]{lv} // 0)) }),
     npcs => actors($npcsList),
     portals => actors($portalsList)};
}

sub tick {
    return if time - $last < FRAME_S;
    $last = time;
    return unless in_game() && wanted();
    my $dir = R1Log::dir();
    my $data = eval { $json->encode(snapshot()) } or return;
    open(my $fh, '>:raw', "$dir/live.json.tmp") or return;
    print $fh $data;
    close $fh;
    rename("$dir/live.json.tmp", "$dir/live.json");  # a reader holding the old file only costs one frame
}

sub unload {
    Plugins::delHooks($hooks) if $hooks;
}

1;
