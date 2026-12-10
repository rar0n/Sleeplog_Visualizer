# Sleeplog Visualizer

<img width="1899" height="1300" alt="image" src="https://github.com/user-attachments/assets/0e94671a-6d65-45cb-b87e-85eeac3d7469" />

<img width="1899" height="1300" alt="image" src="https://github.com/user-attachments/assets/4e0c2774-0e6b-4171-b5d8-fb173f489d0d" />


## Features (WIP)

Visualize sleep logs and statistics
- Optionally multi-charted for multiple days on the same row (double-charted etc. to see patterns easier)
- Plots (Graphs)
- Primarily imported from Sleepmeter FE (An awesome Android app! Btw not affiliated with it, just a fan).
  - I suppose you could enter it manually in the Sleep table as well. But it's not optimized for it (kinda rudimentary).
  - There's also an Import from my own never published Processing java program, but that's just for me (and kind of useless now that I have imported its data).
- Predictions past last log entry

### Nice-to-have
- Export to pdf
- Dark / Light theme with lots of color settings
- A few (a lot) other settings
- Predictions
  - A few different types of predictions
  - I highly recommend the DFT Fourier epicycles prediction type (screenshot above, red field, unlogged / future atm)
    - It might not be more accurate, but it looks much better imho, and who knows, maybe it is, depending on settings
    - Experiment with its settings (epicycles etc)
  - "Difficult to see. Always in motion is the future" - Yoda
- Custom chart day length
  - 24 hour days (for the Earthlings)
  - Mars (because Mars)
  - Non-24 completely custom length, or taken from a statistics analysis day length.
    - So you can see those diagonal sleep marks straighten out (maybe)

### Road map / planned wish list / Maybe

- Not sure yet, layout, QOL features?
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
