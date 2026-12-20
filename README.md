<p align="center">
  <img src="docs/media/night-trap-banner.svg" width="100%" alt="Night Trap for Sega Saturn, an unofficial fan port: Sega CD 32X edition, native port, browser patcher. Not affiliated with Sega.">
</p>

# Night Trap for Sega Saturn

![Release: v0.1.1](https://img.shields.io/badge/release-v0.1.1-2ea44f)
![Beetle Saturn: 95/95 Augers](https://img.shields.io/badge/Beetle%20Saturn-95%2F95%20Augers-2ea44f)
![Saturn with SAROO: working](https://img.shields.io/badge/Saturn%20with%20SAROO-working-2ea44f)

Night Trap was my favorite game as a kid. So when a Redditor who'd seen my other Saturn ports asked if I could port it, I was delighted. Happy to.

Why Saturn? The 32X edition needs a Genesis, a Sega CD and a 32X, all working. I don't own a working 32X. I do own a working Saturn. A Saturn and a SAROO also cost a lot less than that three-console stack.

It's a native Saturn player for the US Sega CD 32X edition. Your two discs supply the footage and the voices.

[**Build both Saturn discs in your browser**](https://t3chnaztea.github.io/night-trap-saturn/) · [Download the v0.1.1 patcher ZIP](https://github.com/t3chnaztea/night-trap-saturn/releases/download/v0.1.1/night-trap-saturn-patcher.zip)

> [!NOTE]
> **Status:** v0.1.1 passed in Beetle Saturn. All 95 Augers caught, good ending reached. v0.1.0 boots and plays on a burned CD-R in a real Saturn. A player confirmed RC1 works on a real Saturn with SAROO.

<p align="center">
  <a href="docs/media/gameplay.mp4"><img src="docs/media/gameplay.gif" width="400" alt="The entryway camera, then a switch to the living room, where a trap catches an Auger and the count goes from 25 to 26"></a>
</p>

*RC2 in Beetle Saturn.* Listen for "red" in the entryway. At 0:17 the living room trap takes my catch count from 25 to 26. [Watch the 21-second clip with sound](docs/media/gameplay.mp4).

## Who's behind this

Software's my day job. This is my third Saturn port, after [Sonic CD](https://github.com/t3chnaztea/sonic-cd-saturn) and [Snatcher](https://github.com/t3chnaztea/snatcher-saturn).

I build these with frontier AI models, so most of the code is AI work. The goal is to keep the artistic intent intact: the original footage, the original voices, the original timing. I check every build against the original footage, then test on my own console. Another player got Night Trap running on a Saturn with SAROO.

It's free, for the community. If a few more people end up playing Night Trap, even better.

## Controls

These are the controls.

| Saturn pad | What it does |
| --- | --- |
| D-pad | Switch cameras |
| A | Open or close the floor plan |
| B | Fire the trap when the meter turns red |
| C | Cycle the access code to the color you heard |
| Start | Skip the briefing, pause or resume |

## Build your discs

You need both discs of **Night Trap (USA) (Sega CD 32X) (RE-1)**. Put each disc's CUE and BIN files in its own folder. The patcher ships no game footage or audio. It all comes from your copies.

1. Open the [browser patcher](https://t3chnaztea.github.io/night-trap-saturn/). Pick the Disc 1 and Disc 2 folders.
2. Click **Build Saturn discs**. Your files stay in your browser.
3. Download each BIN and CUE pair into its own folder. Both pairs are named `night-trap.bin` and `night-trap.cue`.

You only get downloads if both finished images match the build I tested, byte for byte.

<details>
<summary>Command line or offline</summary>

Unzip the [v0.1.1 patcher](https://github.com/t3chnaztea/night-trap-saturn/releases/tag/v0.1.1). From that folder, with Python 3.12 or later:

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

- RC1 works on a Saturn with SAROO.
- The SD card swap at 13:26 is only proven as a tray swap in the emulator. If it fails on your console, boot disc 2.
- Only the US 32X RE-1 discs work. Other releases get rejected.
- The browser patcher is only tested in desktop Chrome.
- RC1 and RC2 stopped on a red screen on a burned CD-R, in SSF and in Yaba Sanshiro. v0.1.0 fixed that, and a player confirmed it on a burned CD-R.
- On a real 2x drive, v0.1.0 stalls for about half a second when a trap fires, while the drive seeks to the capture footage. v0.1.1 reads that footage ahead, so the cut plays from RAM. In an emulator with real-drive seek times the stall went from 34 frames to 2. A burned CD-R test is pending ([#2](https://github.com/t3chnaztea/night-trap-saturn/issues/2)).
- MiSTer is untested.

Playtesting on a real Saturn is the most valuable thing you can do for this port. A phone photo of the screen helps a lot. [How to send a playtest](CONTRIBUTING.md).

## Troubleshooting

The patcher checks each disc folder before it builds anything. It needs both discs of Night Trap (USA) (Sega CD 32X) (RE-1), as BIN/CUE, one folder per disc. Track 1 of each disc has to match Redump: [Disc 1](http://redump.org/disc/17550/) is 617,061,312 bytes, SHA-1 `bc82cbb533b7fe941e0ec86c0a7a479417469b47`. [Disc 2](http://redump.org/disc/17551/) is 515,278,512 bytes, SHA-1 `1414ef85a01c605eec5d53b4d82f281540b3fc64`. Every error links to its row here.

| Error | Fix |
|---|---|
| <a id="archive"></a>That's a ZIP/7z/RAR archive | Extract it, then pick the folder with the CUE and BIN files. |
| <a id="compressed-image"></a>That's a CHD or ECM | Convert back to BIN/CUE first. CHD: `chdman extractcd -i game.chd -o game.cue -ob game.bin`. ECM: `unecm`. |
| <a id="cooked-image"></a>That's an ISO or a 2048-byte data track | The patcher needs raw 2352-byte BIN/CUE. An ISO can't be turned back. Use your own clean BIN/CUE dump. |
| <a id="sheet-only"></a>The CUE lists a BIN that isn't there | Put every BIN next to the CUE, with the names the CUE uses. |
| <a id="missing-cue"></a>BIN files but no CUE | Put the CUE from your dump in the same folder. |
| <a id="no-disc-image"></a>No disc image in the folder | Pick the folder that holds that disc's CUE and BIN files. |
| <a id="wrong-folder"></a>More than one CUE in the folder | One disc per folder. Pick Disc 1's folder under Disc 1 and Disc 2's under Disc 2. |
| <a id="bad-cue"></a>The CUE doesn't read right | Use the CUE that came with your dump, unedited. Track 1 has to be MODE1/2352. |
| <a id="empty-file"></a>The file is empty | The copy didn't finish. Copy it again. |
| <a id="wrong-file"></a>That's a web page or PDF | That's a saved page, not the game. Use your own clean dump. |
| <a id="too-small"></a>Track 1 is smaller than the clean dump | It's trimmed or incomplete. Use a full dump. |
| <a id="too-large"></a>Track 1 is bigger than the clean dump | Different release or extra data. Check it against the checksum. |
| <a id="checksum-mismatch"></a>Wrong checksum | Bad dump, modified file or another release. Night Trap also came out on plain Sega CD, 3DO, PC and Mac. Only the US 32X RE-1 discs work. |
| <a id="wrong-region"></a>That's the Europe Mega-CD 32X release, a 3DO, Saturn or non-Sega CD disc | Wrong release. Only the US discs work. |
| <a id="disc-swapped"></a>Disc 1 and Disc 2 are in the wrong slots | Swap the folders. |
| <a id="already-patched"></a>Already patched | It's a Saturn disc this patcher built. Use it directly. |
| <a id="out-of-memory"></a>Ran out of memory | Close other tabs. Use desktop Chrome or Firefox. |
| <a id="mobile-browser"></a>Phone or tablet | Use a computer. |
| <a id="browser-unsupported"></a>Browser can't run the patcher | Use desktop Chrome or Firefox. |
| <a id="file-unreadable"></a>Lost access to the file | Copy the folders to a local drive, reload, pick them again. |
| <a id="unexpected"></a>Something went wrong | Copy the diagnostic line and [open an issue](https://github.com/t3chnaztea/night-trap-saturn/issues/new) with it. |

To check every error case without game data: `node tools/test_patcher_errors.js`.

## License

My port code is [MIT licensed](LICENSE). Night Trap and its footage belong to their owners. [Third-party notices](THIRD-PARTY.md).
