<p align="center">
  <img src="docs/media/night-trap-banner.svg" width="100%" alt="Night Trap for Sega Saturn, an unofficial fan port: Sega CD 32X edition, native port, browser patcher. Not affiliated with Sega.">
</p>

# Night Trap for Sega Saturn

![Prerelease: v0.1.0-rc1](https://img.shields.io/badge/prerelease-v0.1.0--rc1-orange)
![Beetle Saturn: 95/95 Augers](https://img.shields.io/badge/Beetle%20Saturn-95%2F95%20Augers-2ea44f)
![Saturn with SAROO: working](https://img.shields.io/badge/Saturn%20with%20SAROO-working-2ea44f)

Night Trap was my favorite game as a kid. So when a Redditor who'd seen my other Saturn ports asked if I could port it, I was delighted. Happy to.

Why Saturn? The 32X edition needs a Genesis, a Sega CD and a 32X, all working. I don't own a working 32X. I do own a working Saturn. A Saturn and a SAROO also cost a lot less than that three-console stack.

It's a native Saturn player for the US Sega CD 32X edition. Your two discs supply the footage and the voices. The Saturn runs the cameras, the access codes and the traps. All eight rooms run on one clock. Duck out of a conversation, come back, and you hear what they're saying now.

[**Build both Saturn discs in your browser**](https://t3chnaztea.github.io/night-trap-saturn/) · [Download the RC1 patcher ZIP](https://github.com/t3chnaztea/night-trap-saturn/releases/download/v0.1.0-rc1/night-trap-saturn-patcher.zip)

> [!NOTE]
> **Status:** RC1 passed in Beetle Saturn. All 95 Augers caught, good ending reached. A player confirmed RC1 works on a real Saturn with SAROO.

<p align="center">
  <a href="docs/media/gameplay.mp4"><img src="docs/media/gameplay.gif" width="400" alt="The entryway camera, then a switch to the living room, where a trap catches an Auger and the count goes from 25 to 26"></a>
</p>

*RC1 in Beetle Saturn.* Listen for "red" in the entryway. At 0:17 the living room trap takes my catch count from 25 to 26. [Watch the 21-second clip with sound](docs/media/gameplay.mp4).

## Who's behind this

Software's my day job. This is my third Saturn port, after [Sonic CD](https://github.com/t3chnaztea/sonic-cd-saturn) and [Snatcher](https://github.com/t3chnaztea/snatcher-saturn).

I build these with frontier AI models, so most of the code is AI work. The goal is to keep the artistic intent intact: the original footage, the original voices, the original timing. I check every build against the original footage, then test on my own console. Another player got Night Trap running on a Saturn with SAROO.

It's free, for the community. If a few more people end up playing Night Trap, even better.

## Controls

These are the RC1 controls shown in the clip.

| Saturn pad | What it does |
| --- | --- |
| D-pad | Switch cameras |
| A | Open or close the floor plan |
| B | Fire the trap when the meter turns red |
| C | Cycle the access code to the color you heard |
| Start | Skip the briefing, pause or resume |

In the source build, the D-pad moves the green cursor. A tunes that camera. Start opens the floor plan and pauses the clock. B fires when the indicator turns red. C changes the code.

## Build your discs

You need both discs of **Night Trap (USA) (Sega CD 32X) (RE-1)**. Put each disc's CUE and BIN files in its own folder. The patcher rejects anything else before it writes a file. The patcher ships no game footage or audio. It all comes from your copies. Don't own it? The [25th Anniversary Edition](https://store.steampowered.com/app/643620/) is on Steam.

1. Open the [browser patcher](https://t3chnaztea.github.io/night-trap-saturn/). Pick the Disc 1 and Disc 2 folders.
2. Click **Build Saturn discs**. Your files stay in your browser.
3. Download each BIN and CUE pair into its own folder. Both pairs are named `night-trap.bin` and `night-trap.cue`.

You only get downloads if both finished images match the build I tested, byte for byte.

<details>
<summary>Command line or offline</summary>

Unzip the [RC1 patcher](https://github.com/t3chnaztea/night-trap-saturn/releases/tag/v0.1.0-rc1). From that folder, with Python 3.12 or later:

```sh
python3 tools/patcher.py "/path/to/disc1/game.cue" "/path/to/disc2/game.cue" output
```

The pairs land in `output/Disc 1/` and `output/Disc 2/`. Same byte-for-byte check as the browser.

For the browser patcher offline, run `python3 -m http.server --bind 127.0.0.1 --directory docs` in that folder and open `http://localhost:8000`.

</details>

## Put it on SAROO

Copy the pairs to the card like this. Then append the [Night Trap entry](docs/saroocfg.txt) to your existing `SAROO/saroocfg.txt`.

```text
SAROO/ISO/
├── Night Trap Disc 1/
│   ├── night-trap.bin
│   └── night-trap.cue
└── Night Trap Disc 2/
    ├── night-trap.bin
    └── night-trap.cue
```

Boot disc 1. At 13:26 the game saves a checkpoint to the Saturn's internal backup memory and asks for disc 2. Two ways to continue:

- Eject the SD card at the prompt, wait two seconds, put it back and press Start.
- Or boot disc 2 and press Start. It loads the checkpoint.

## What's tested

All of this is RC1 in Beetle Saturn. My route follows [Christopher Hopkins's Night Trap guide](https://gamefaqs.gamespot.com/segacd/920185-night-trap/faqs/53217).

| Result | What ran |
| --- | --- |
| 95 of 95 | Augers caught in an 83-move scripted run, through the good ending and the credits |
| 79 of 79 | Trap presses where the picture matched the original footage |
| 4 of 4 | Spoken access code changes heard and matched |
| 52 of 52 | Catch count in the 13:26 save. A fresh emulator booted disc 2 and kept going from the same room and code |
| Loss scene | I let Lisa's rescue window close. The original loss film played |
| Byte for byte | Chrome and Python each rebuilt both tested discs from the release ZIP. Both refused a wrong original |

## Known issues

- RC1 works on a Saturn with SAROO. I don't have the console model or firmware from that test.
- The SD card swap at 13:26 is only proven as a tray swap in the emulator. If it fails on your console, boot disc 2.
- Only the US 32X RE-1 discs work. Other releases get rejected.
- The browser patcher is only tested in desktop Chrome.
- A player got a red screen in SSF. I checked both RC1 images. I don't have the SSF build or the cause yet.
- MiSTer and burned CD-Rs are untested.

If you test it on another console, open an issue with your Saturn model, SAROO firmware and what you saw.

## License

My port code is [MIT licensed](LICENSE). Night Trap and its footage belong to their owners. [Third-party notices](THIRD-PARTY.md).
