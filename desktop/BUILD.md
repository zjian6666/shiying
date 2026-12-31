# Building Shiying 2.0.0

These steps describe the Apple Silicon build host used for the three packages. Normal desktop users can open the packaged app directly. To run the source tree without building desktop binaries, see [the main README](../README.en.md).

## Toolchain and runtime folders

Install the Apple Command Line Tools, Node.js 24 and a standalone CPython 3.12 for the build host. Use a fresh working folder. The ignored `runtime` directories must contain relocatable [python-build-standalone](https://github.com/astral-sh/python-build-standalone/releases) install trees for the given architecture. The standalone executables used here embed libpython. Check with `otool -L` before substituting another distribution.

| Folder | What this build used |
| --- | --- |
| `runtime/python` | arm64 macOS CPython 3.12.16 with `bin/python3.12` and `lib/python3.12` |
| `runtime-Intel备份/python` | x86_64 macOS CPython 3.12.14 with the same layout |
| `build/venv` | arm64 Python 3.12 virtual environment |
| `build/deps/intel` | Intel macOS wheels |
| `build/deps/win` | Windows x64 wheels for the embedded CPython 3.14.11 runtime |

`desktop/prepare.py` retrieves the two macOS Node archives, Windows Node archive, Windows embeddable Python, WebView2 SDK and license text. It checks the digests recorded in `desktop/package.py` and extracts selected SDK files. It reuses the files in `build/cache` when present. The original macOS interpreter trees are supplied separately.

## Prepare the dependencies

Run from the project root on the build host. The lock file pins the packages tested with the clients. The Python tools for building and auditing are installed outside the app's site-packages.

```bash
runtime/python/bin/python3.12 -m venv build/venv
source build/venv/bin/activate
python -m pip install --only-binary=:all: --no-compile -r desktop/packages.lock
python -m pip install --only-binary=:all: --no-compile --target build/deps/intel \
  --platform macosx_13_0_x86_64 --implementation cp --python-version 3.12 --abi cp312 \
  -r desktop/packages.lock
python -m pip install --only-binary=:all: --no-compile --target build/deps/win \
  --platform win_amd64 --implementation cp --python-version 3.14 --abi cp314 \
  -r desktop/packages.lock
python -m pip install --target build/deps/tools --no-compile ziglang==0.14.1 pefile==2024.8.26
npm install --prefix build/node-tools sharp@0.35.6 playwright@1.62.1
export NODE_PATH="$PWD/build/node-tools/node_modules"
python -B desktop/prepare.py
```

## Compile and assemble

```bash
python -B desktop/build_native.py
python -B desktop/package.py macOS-arm64 macOS-x86_64 Windows-x64
PYTHONPATH=build/deps/tools python -B desktop/verify.py
```

The build compiles the project SVG into macOS and Windows icons, builds the Cocoa/WebKit hosts with Clang and the Win32/WebView2 host with Zig, then assembles only the permitted source files and runtime components. The Windows resource compiler uses the Windows SDK event token ABI defined in `EventToken.h`. The release uses ad hoc signing on macOS. Publishing notarized or Authenticode-signed builds requires the publisher's own signing credentials.

For incremental application edits, rerun packaging after updating the host or app files. When changing a runtime or wheel set, use a fresh staging tree. The `--stage-root` option chooses a directory beneath `build/`. The disk-image comparison script expects the default `build/stage`.

## Verify the local build

```bash
python -B -m unittest discover -s tests -v
PYTHON="$PWD/build/venv/bin/python" node tests/ui.cjs
APP="$PWD/build/stage/macOS-arm64/拾影.app/Contents/Resources/app"
"$APP/runtime/python/bin/python3.12" -E -s -B -X utf8 tests/run_packaged.py "$APP"
"$APP/runtime/python/bin/python3.12" -E -s -B -X utf8 "$APP/selfcheck.py"
```

The UI suite uses a temporary profile and Chrome. Set `CHROME` if it lives outside the usual macOS Applications directory. The media suite listens on an ephemeral loopback port and enables only that exact test origin inside the test process. The desktop app retains its public URL checks.

For Windows, extract the full package, run `SelfCheck.cmd`, launch `Shiying.exe` and check the WebView2 window on Windows. To run the transfer suite with the embedded interpreter, set `APP` to the absolute path to the extracted `Shiying\app` folder and run the following command from the source tree in PowerShell.

```powershell
& "$env:APP\python\python.exe" -I -B -X utf8 tests\run_packaged.py "$env:APP"
```

Online samples can change or expire. Use `python tests/check_public.py --matrix` for all groups, or choose a subset with `--more`, `--alternate` or `--extended`. These runs do not use a browser profile. Those checks request metadata and download only the CC0 flower clip to temporary storage. The separate `--open-media` test also checks a [public-domain silent film on Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Roundhay_Garden_Scene.ogv) for legacy codec compatibility and decodes both clips using FFmpeg.

To verify a real transfer from the UI against the staged Apple Silicon app, run the following optional network check. It uses only the CC0 flower sample in a disposable directory.

```bash
SHIYING_APP="$APP" PYTHON="$APP/runtime/python/bin/python3.12" node tests/ui.cjs --open-media
```

## Package and check the archives

```bash
python -B desktop/package.py macOS-arm64 macOS-x86_64 Windows-x64 --package
PYTHONPATH=build/deps/tools python -B desktop/verify.py --archives
python -B desktop/check_images.py
python -B desktop/release.py
```

The disk-image check mounts each generated DMG read-only, verifies executable modes, file digests and signatures, starts the native host for the local CPU, and ejects each image. The Windows archive check compares each decompressed file with its staged source and verifies the ZIP CRC. The release script writes an allowlisted source ZIP, installation guide, test report and checksums to `dist`. Review [the dependency notices](ThirdParty.txt) before distributing any binary packages.
