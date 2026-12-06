<p align="center">
  <img src="docs/media/night-trap-banner.svg" width="100%" alt="Night Trap for Sega Saturn. Eight camera switches and a red trap meter.">
</p>

# Night Trap for Sega Saturn

Switch cameras in *Night Trap* and the other seven rooms keep going. Leave the entryway halfway through a conversation, check the driveway, then come back. You should hear what they're saying **now**. That was the part I wanted to get right on Saturn.

I wrote a native Saturn player for the US Sega CD 32X edition. Your discs supply the original footage and voices. The Saturn runs the cameras, access codes and traps.

[**Build both Saturn discs in your browser**](https://t3chnaztea.github.io/night-trap-saturn/) · [Download the RC1 patcher ZIP](https://github.com/t3chnaztea/night-trap-saturn/releases/download/v0.1.0-rc1/night-trap-saturn-patcher.zip)

> **RC1 has passed in Beetle Saturn.** My scripted run caught all 95 Augers and reached the good ending. I still need to test this build on my Japanese Saturn with SAROO.

## Inside the Martin house

At 5:40 in my test run, I heard the new access code in the entryway. Fourteen seconds later I caught an Auger in the living room. Both scenes run on the same clock. When you switch rooms, the player looks up the scene that's underway and seeks to the right frame on the disc. The Saturn's SH-2 decodes the picture. Its sound chip plays the dialogue.

| Saturn pad | What it does |
| --- | --- |
| D-pad | Switch cameras |
| A | Open or close the original floor plan |
| B | Fire the trap when the meter turns red |
| C | Cycle through access codes to select the color you heard |
| Start | Skip the briefing, pause or resume |

## Build your copy

You'll need both discs of **Night Trap (USA) (Sega CD 32X) (RE-1)**. Put each disc's CUE sheet and BIN tracks in its own folder. The patcher checks both data tracks before it starts. Game footage and audio come from your copies. The [25th Anniversary Edition](https://store.steampowered.com/app/643620/) is available separately.

1. Open the [browser patcher](https://t3chnaztea.github.io/night-trap-saturn/). Select the Disc 1 and Disc 2 folders.
2. Click **Build Saturn discs**. Your files stay in your browser.
3. Download each BIN and CUE pair into its own folder. Both pairs use the names `night-trap.bin` and `night-trap.cue`.

<details>
<summary>Command line or offline browser</summary>

Unzip the [RC1 patcher](https://github.com/t3chnaztea/night-trap-saturn/releases/tag/v0.1.0-rc1). From the extracted folder, run this with Python 3.12 or later. Replace the two CUE paths with yours.

```sh
python3 tools/patcher.py "/path/to/disc1/game.cue" "/path/to/disc2/game.cue" output
```

You'll find the pairs under `output/Disc 1/` and `output/Disc 2/`. The Python and browser patchers check both finished images against the tested build.

To use the browser patcher offline, run `python3 -m http.server --bind 127.0.0.1 --directory docs` from the extracted folder. Open `http://localhost:8000`.

</details>

## Put it on SAROO

Copy the pairs to the card like this. Append the [Night Trap entry](docs/saroocfg.txt) to your existing `SAROO/saroocfg.txt`.

```text
SAROO/ISO/
├── Night Trap Disc 1/
│   ├── night-trap.bin
│   └── night-trap.cue
└── Night Trap Disc 2/
    ├── night-trap.bin
    └── night-trap.cue
```

Boot disc 1. At 13:26, the game writes a checkpoint to the Saturn's internal backup memory. For my SAROO test, I'll eject the SD card at the disc prompt, wait two seconds, reinsert it and press Start. You can also boot disc 2 and press Start to load the checkpoint.

## How I checked it

I checked my route against [Christopher Hopkins's Night Trap guide](https://gamefaqs.gamespot.com/segacd/920185-night-trap/faqs/53217). My test sends Saturn pad inputs to Beetle. It listens for four code announcements and checks the picture after each of the 79 trap presses against the original footage.

The perfect run finished at **95/95** and played through the credits. I also let Lisa's rescue window close. The original loss scene played. At the disc break, the save had **52/52** caught. I loaded it from disc 2 in a fresh emulator session. Same room, same code, same count.

## License

My port code is [MIT licensed](LICENSE). The game and its footage belong to their respective owners. [Third-party notices](THIRD-PARTY.md).
