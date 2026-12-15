# Sleeplog Visualizer

## Features (WIP)

- Visualize sleep logs
  - Primarily imported from Sleepmeter FE (An awesome Android app! Btw not affiliated with it, just a fan).
    - I suppose you could enter it manually in the Sleep table as well if you are so inclined.
  - Optionally multi-plotted chart for multiple days on the same row (double-plotted etc. to see patterns easier)
- Graphs (Plots)
- Predictions past last log entry
  - "Difficult to see. Always in motion is the future" - Yoda

<img width="3496" height="2600" alt="image" src="https://github.com/user-attachments/assets/5bbd12ed-941d-4dbb-835a-3e9f63aec38b" />


<img width="3496" height="2600" alt="image" src="https://github.com/user-attachments/assets/2f549c7a-f531-4be8-94f1-34492f16127f" />



### Nice-to-have
- Export to pdf
- Import / Export sleep logs (Mainly Sleepmeter FE .csv)
- Dark / Light theme, lots of color settings (optionally)
- A few (a lot) other settings
- Predictions
  - A few different types of predictions
  - I highly recommend the DFT Fourier epicycles prediction type (screenshot above, red field, unlogged / future atm)
    - It might not be more accurate, but it looks much better imho, and who knows, maybe it is, depending on settings
    - Experiment with its settings (epicycles etc)
- Custom chart day length
  - 24 hour days (for the Earthlings)
  - Mars (because Mars)
  - Non-24 completely custom length, or taken from a statistics analysis day length.
    - So you can see those diagonal stair steps straighten out (ish)
- Awake window overlay (badly named but for now it is what it is)
  - Given a time window, Check how much or how often you'd be awake here
    - (and with predictions, how much you'd likely - maybe - would be awake. E.G. 9-17, monday-friday)

### Road map / planned wish list / Maybe

- Not sure yet, layout tweaks, more plots/graphs, QOL features?
- Complete this Readme?

### Vibe coded

Well, yes and no! (But mostly kind of entirely yes). I don't know Python that well. But Claude does! :-)
- No, as it started out as a Processing Java program I made about a decade ago and tweaked a bit over the years (before AI as we know it today).
- Yes, as I asked Claude to convert it to Python for some reason (I guess as Claude's proved very proficient in it). So this is that program on steroids, it's **much** improved!


## Install

Requires Python 3.10 or newer.

### Getting the program

Either download the repository as a ZIP file from the GitHub page
(green **Code** button, then **Download ZIP**) and extract it into a folder,
or use `git` to clone it into a local folder:

```bash
git clone https://github.com/rar0n/Sleeplog_Visualizer.git
cd Sleeplog_Visualizer
```

With a clone, `git pull` later fetches updates.




### Linux

1. Get the program into a folder (see above). `cd` to that folder or just
   right-click the folder and select "Open in Terminal".
2. Install dependencies into a venv (virtual environment):
   ```bash
   python3 -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   ```
   (If `python3 -m venv` complains about `ensurepip`, you may need
   `sudo apt install python3-venv`.)

### Windows

1. Install [Python](https://www.python.org/downloads/windows/) if you haven't.
   In the installer, tick **"Add python.exe to PATH"**.
2. Get the program into a folder (see above). In File Explorer, open the folder,
   type `cmd` (or `powershell`) in the address bar and press Enter, to open a
   terminal there.
3. Create the venv and install dependencies. The venv is created the same way
   in both shells, only activating it differs:

   **Command Prompt:**
   ```bat
   python -m venv venv
   venv\Scripts\activate
   pip install -r requirements.txt
   ```

   **PowerShell:**
   ```powershell
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
   (If PowerShell refuses to run the activate script with an error about
   execution policies, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`
   once, or just use Command Prompt.)

   If `python` isn't found, try `py -m venv venv` instead.

(The venv prompt shows `(venv)` when it's active. Activate it again in each new terminal.)


## Usage

Run it by starting `main.py` from its folder, in a terminal.
You must activate the virtual environment (venv) first:

Linux:
```bash
source venv/bin/activate
python3 main.py
```
Windows (Command Prompt):
```bat
venv\Scripts\activate
python main.py
```
Windows (PowerShell):
```powershell
.\venv\Scripts\Activate.ps1
python main.py
```


## Sleep / wake handling (how the statistics are counted)
(Claude wrote most of this section)

Settings → **Sleep / wake handling** decides what counts as a sleep, a wake and a day.
It changes the Chart tab's **Statistics** panel, the Plots, the day length (τ), the trend line and
the projections. The chart itself always shows the blocks exactly as logged.
All of these are shared by all themes.

### Naps
- **Naps: shorter than** (default 120 min): any sleep shorter than this is a nap.
- **Ignore naps (merge them into the wake)** (default on):
  - On: naps are left out of the sleep rows (Sleeps, Sleep: mean / median), and the time napping
    counts as awake. A wake then runs from one *main* sleep to the next, and Cycle: mean and τ
    use main sleeps only.
  - Off: every sleep counts as a sleep, naps included, and wakes are between all sleeps.
- **Add naps to the sleep before** (only with Ignore naps on, default off): a main sleep's length
  gets the naps after it (up to the next main sleep), and that time leaves the wake's length,
  so sleep + wake = the whole cycle. E.g. 4 h sleep + 1 h nap = a 5 h sleep. Falling asleep and
  waking up times stay as logged.

### Short wakes (the opposite of naps)
- **Short wake: shorter than** (default 30 min): any wake shorter than this, between two sleeps,
  is a short wake (wake after sleep onset).
- **Ignore short wakes (merge them into the sleep)** (default on):
  - On: sleeps with only a short wake between them are one sleep, from the first onset to the
    final wake-up, and the short wake counts as sleep (the mirror of ignored naps).
    *Sleep: time asleep* and *Sleep per 24 h* still leave the short wakes out.
  - Off: each one is an ordinary wake, with its own wake-up and sleep onset.
- **Add short wakes to the wake after** (only with Ignore short wakes on, default off): a sleep's
  merged short wakes leave its length and are added to the wake right after it.
- Merging happens *before* the nap check. So a nap-sized piece joined to a sleep by a short wake
  is part of that sleep, not a nap, and two naps joined by a short wake can add up to a main sleep.

### Marked sleeps
Sleeps marked in the Sleep table's Mark column (Alarm / Delayed, saved in .json logs only).
- **Leave marked sleeps out of fits** (default on): τ, the trend line and the projections skip
  a Delayed sleep's onset and an Alarm sleep's length and wake-up. Their days still count.
- **Leave marked sleeps out of the plots** (default off). The Statistics panel always keeps them.

### Non-24 days
- **Use day limits** (default on) with **Shortest day** (default 12 h) and **Longest day**
  (default 72 h). A "day" is counted from the first main sleep onset of the day to the next.
  A shorter span is a split night (part of the same day); a longer span is a gap in the log and
  is left out. Used by Cycle: mean, Day length (τ), the trend line and the Non-24 plots.
- Off: every span from one main sleep to the next is a day, however short or long. Split nights
  then count as extra days, so τ comes out shorter.

### What stays the same
- **Totals** (Total sleep, Total awake, Total sleep + awake) are real logged time. They don't
  change with these settings: naps are always part of Total sleep, short wakes of Total awake.
- **Naps** and **Short wakes** rows (count, mean, total time) always show, whatever the Ignore
  settings, and always use the limits above.
- The "Add ... to the sleep before / wake after" options only change lengths (Sleep and Wake
  mean / median, cycle-based stats, the length plots). Times of day, the totals, τ, Phase shift,
  the periodogram and the projections are not affected.
- Hover a row name in the Statistics panel to see how that row is counted with the current
  settings.
