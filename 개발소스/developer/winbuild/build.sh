set -eu
cd "$(dirname "$0")"
x86_64-w64-mingw32-windres --preprocessor=x86_64-w64-mingw32-gcc-posix --preprocessor-arg=-E --preprocessor-arg=-xc --preprocessor-arg=-DRC_INVOKED -i launcher.rc -o launcher.o
x86_64-w64-mingw32-gcc-posix -municode -mwindows -Wall -Wextra -Wno-unused-parameter -O2 -s -static -Wl,--dynamicbase,--nxcompat,--high-entropy-va -finput-charset=UTF-8 launcher.c launcher.o -o ../dist/ChaeumLAB_R5_2/ChaeumLAB_R5_2.exe
