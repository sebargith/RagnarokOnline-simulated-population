# R1 plugins: one append-only event writer for $R1_OBSERVER_DIR/events.jsonl.
# JSON is UTF-8 encoded (OpenKore holds NPC text and names as character strings,
# serverEncoding Western), so the supervisor reads every line as valid UTF-8.
package R1Log;
use strict;
use warnings;
use JSON::PP;
use Time::HiRes qw(time);

my $json = JSON::PP->new->utf8->canonical;

sub dir {
    return $ENV{R1_OBSERVER_DIR} || die "R1_OBSERVER_DIR is not set\n";
}

sub event {
    my ($type, $data) = @_;
    open(my $fh, '>>:raw', dir() . '/events.jsonl') or return;
    print $fh $json->encode({t => 0 + sprintf('%.3f', time), type => $type, %{$data || {}}}) . "\n";
    close $fh;
}

1;
