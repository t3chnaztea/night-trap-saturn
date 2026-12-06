# Third-party notices

[sources.lock.json](sources.lock.json) pins the build and test dependencies.

The Saturn executable uses [Yaul](https://github.com/yaul-org/libyaul). Its MIT license follows. The SDK supplies the Saturn boot header components.

Copyright (c) 2012-2023 Israel Jacquez <mrkotfw@gmail.com>

Permission is hereby granted, free of charge, to any person obtaining
a copy of this software and associated documentation files (the
"Software"), to deal in the Software without restriction, including
without limitation the rights to use, copy, modify, merge, publish,
distribute, sublicense, and/or sell copies of the Software, and to
permit persons to whom the Software is furnished to do so, subject to
the following conditions:

The above copyright notice and this permission notice shall be
included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE
LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION
OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION
WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

[Beetle Saturn](https://github.com/libretro/beetle-saturn-libretro) supplies the local emulator and CD sector encoder. Its source tree includes component-specific license notices. GCC and GNU Binutils supply the SH-2 compiler and assembler. Each dependency retains its upstream license.

The host decoder tests use Paul Jensen's SCAT 1.1 as a reference. The [SCAT source release](https://sourceforge.net/projects/sgaconversionandanalysistool/files/) has SHA-256 `858cf4897c83a8e125d754cacdad7658a6244d86bd7de50a55132ca6a727dd5b`. To build the local reference, pass that ZIP and an empty directory under `build/` to `python3 tools/build_scat_reference.py`. It requires the .NET 11 SDK. Each reference output row contains the frame number, raw timecode, width, height, and SHA-256 of the RGB24 pixels.

The browser patcher uses browser APIs for file selection, SHA-256 and decompression. It has no vendored JavaScript runtime. The CLI uses the Python standard library. The host-only credit decoder test uses the FFmpeg libraries installed on your machine. The patcher doesn't distribute those libraries.
