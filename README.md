# Night Trap for Sega Saturn

I ported Night Trap to the Sega Saturn. You can build both Saturn discs from your own US Sega CD 32X RE-1 discs.

> You'll need both discs of **Night Trap (USA) (Sega CD 32X) (RE-1)**. The patcher includes the player and a disc layout. Your discs supply the game data. The [25th Anniversary Edition](https://store.steampowered.com/app/643620/) is available separately.

## Build the discs

Put each disc's CUE and BIN files in its own folder. Open the [browser patcher](https://t3chnaztea.github.io/night-trap-saturn/) and select both folders. The patcher checks the SHA-256 of both input tracks before it builds anything.

To use the command line, run this from the patcher folder with Python 3.12 or later.

```sh
python3 tools/patcher.py "/path/to/disc1/game.cue" "/path/to/disc2/game.cue" output
```

You'll get `Disc 1/night-trap.bin` and `Disc 2/night-trap.bin`, each with its own CUE. Keep each pair together.

You can also run the browser patcher offline. From the patcher folder, run `python3 -m http.server --bind 127.0.0.1 --directory docs`. Open `http://localhost:8000`. Your disc files stay on your computer.

## Play

Press Start to begin. Use the D-pad to change cameras. A opens the map. C cycles through the access codes. B triggers a trap. Listen for the new code. Select it before you press B when the meter turns red. Start pauses and resumes the game.

On SAROO, put the two image folders next to each other under `SAROO/ISO/`. Use matching folder names that end in `Disc 1` and `Disc 2`, such as `Night Trap Disc 1` and `Night Trap Disc 2`. Append the [Night Trap entry](docs/saroocfg.txt) to your existing `SAROO/saroocfg.txt`.

At 13:26, the player saves a checkpoint in the Saturn's internal backup memory. At the swap prompt on SAROO, eject the SD card. Wait two seconds, reinsert it and press Start. To continue after a power cycle, boot disc 2 and press Start to load the checkpoint.

## Testing

My 83-move test caught all 95 Augers in Beetle Saturn. It reached the good ending and credits. A cold boot from disc 2 loaded the save from 13:26. I used [Christopher Hopkins's guide](https://gamefaqs.gamespot.com/segacd/920185-night-trap/faqs/53217) to check the route.

I rebuilt both images from a clean checkout. The Python patcher and Chrome produced the same BIN and CUE files.

A full playthrough on a Japanese Saturn with SAROO is pending.

## License

I released the port code under the [MIT license](LICENSE). The game and its footage belong to their respective owners. See the [third-party notices](THIRD-PARTY.md).
