Generated folder (except this README). `scripts/fetch-ffmpeg.ps1` downloads the pinned FFmpeg
Windows build, verifies its SHA256 and writes `ffmpeg/ffmpeg.exe`, `ffmpeg/ffprobe.exe`,
`ffmpeg/LICENSE.txt` and `ffmpeg/VERSION.txt` here. Tauri installs them as `<install dir>/ffmpeg/`
(`bundle.resources` in `tauri.conf.json`). Never commit the binaries.

`scripts/fetch-obs-virtualcam.ps1` copies the OBS Virtual Camera driver (two DLLs, the placeholder image and
OBS's GPLv2 license, not OBS itself) from the OBS Studio installed on the build PC into `obs-virtualcam/`.
Tauri installs it as `<install dir>/obs-virtualcam/`; Studio copies it to `%ProgramFiles%\Sarae Virtual Camera\` and registers it there when the operator asks (no-OBS mode).
