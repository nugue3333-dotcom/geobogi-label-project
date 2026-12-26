set -eu
cd "$(dirname "$0")"
tmpdir=$(mktemp -d)
trap 'rm -f "$tmpdir/launcher.res"; rmdir "$tmpdir"' EXIT
"${ZIG:-zig}" rc /fo "$tmpdir/launcher.res" -- launcher.rc
"${ZIG:-zig}" cc -target x86_64-windows-gnu -municode -Wl,--subsystem,windows -O2 -s launcher.c "$tmpdir/launcher.res" -o ../../ChaeumLAB_R5_2.exe
