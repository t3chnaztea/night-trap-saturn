# Contributing

Playtest it on a real Saturn. That's the most valuable thing you can do for this port. Beetle Saturn gets me most of the way, but only a console shows what really happens.

Thank you to everyone who's already played it on real hardware and told me what they saw. One of those reports is how I know RC1 works on a Saturn with SAROO.

## Playtest on real hardware

### What to test

- Cold boot disc 1. Does it reach the briefing?
- Play for a while. Switch cameras, fire traps, change the access code when you hear a new color.
- The disc 2 prompt at 13:26. Try the SD card swap on SAROO, or boot disc 2 and press Start.
- Play to an ending if you've got the time. Good or bad, both count.
- Anything that isn't covered yet: burned CD-Rs, MiSTer, other ODEs, PAL consoles.

A run where everything works is a useful report too.

### What to report

- Saturn model and region. The model number on the label helps.
- How you loaded it: SAROO or another ODE, with its firmware version, or a burned CD-R.
- Burned disc or image file.
- Emulator and version, if you tried one too.
- Build version, like `v0.1.0-rc1`.
- Video connection and display, like composite into a CRT or RGB into an upscaler.
- What happened.
- The steps to get there.

### Screenshots, photos and video

A screenshot or a phone photo of the screen helps a lot. It doesn't need to be pretty. A short video is even better for sound or timing problems.

### Where to post it

Open a [playtest report](https://github.com/t3chnaztea/night-trap-saturn/issues/new?template=playtest_report.yml). One console per report. Found more than one problem? List them all in the same report.

## Never post game data

Don't attach or link disc images, BIN or CUE files, BIOS files or save states. I'll delete them. Photos and videos of the screen are fine.

## Code

Pull requests are welcome. Open an issue first for anything big. Your code goes in under the [MIT License](LICENSE).
