# Persienne

## Purpose

`tools/persienne/core.py` displays a compact desktop popup containing an internal title, QR image, message, two clickable links, and one **Close** button. It prefers the operating system's native UI stack and uses Tkinter only as the final fallback.

## Files

```text
python -m tools.persienne
tools/persienne/templates/
├── windows.tps1
├── macos.tjs
└── linux.tsh
tests/
└── test_python -m tools.persienne
```

The `.t*` extensions deliberately mark backend resources as application-owned templates/resources rather than directly launched user scripts. Python reads their UTF-8 contents and passes them to the appropriate system interpreter.

## Backend selection

| Platform | Primary backend | Resource | Runtime | Fallback |
|---|---|---|---|---|
| Windows | WPF | `windows.tps1` | Windows PowerShell | Tkinter |
| macOS | AppKit | `macos.tjs` | `osascript -l JavaScript` (JXA) | Tkinter |
| Linux | GTK/YAD | `linux.tsh` | POSIX `sh` + YAD | Tkinter |

`macos.tjs` is JavaScript for Automation (JXA), not AppleScript. JXA accesses Cocoa/AppKit through Apple's Objective-C bridge, so AppKit remains the native UI implementation.

On Linux, YAD is not universally installed. If `sh` or YAD is unavailable, Python falls back to Tk. Wayland compositors may control absolute window placement.

## Requirements

Python 3.13+ is the target. The native Windows and macOS paths require no PyPI package. Linux native mode requires `yad`; Tk fallback requires a Python installation with Tk support and a graphical session.

Keep `native_popup_resources` beside `tools/persienne/core.py`. Missing native resources cause that native backend to fail and the application to attempt Tk.

## Popup contract

The popup contains exactly:
1. one small title inside the content;
2. one supplied base64 QR image;
3. one message;
4. two clickable links;
5. one Close button.

By default the first link displays and opens `--uri`; the second displays and opens `--short-url`. `--link-1`, `--link-2`, and their label options allow target/caption overrides without changing the displayed primary values.

The window is borderless, non-resizable, always-on-top, and bottom-right by default. `--window-frame` restores native chrome. `--not-always-on-top` disables topmost behavior.

## QR input

`--qr-base64` accepts raw base64 or a `data:image/...;base64,...` value. For production, `--qr-base64-file` is preferred for large images because command lines have OS/shell size limits and may be visible in process listings.

Example file:

```bash
python python -m tools.persienne --title "Connect device" --message "Scan or open a link." \
  --uri "arrow://session/v1/45a264" --short-url "https://example.com/a8K3x" \
  --qr-base64-file qr.txt --timeout 120
```

## Demo

```bash
python python -m tools.persienne --demo
```

The demo contains an embedded QR and uses the ordinary backend-selection path. To test only Tk:

```bash
python python -m tools.persienne --demo --force-tk
```

## Complete CLI

Run:

```bash
python python -m tools.persienne --help
```

Important options are `--corner {top-left,top-right,bottom-left,bottom-right}`, `--margin`, `--width`, `--qr-size`, `--timeout`, `--window-frame`, `--not-always-on-top`, and `--force-tk`. Content arguments are required unless `--demo` is supplied.

## Native resource protocol

Python passes backend data using `POP_*` environment variables: `POP_TITLE`, `POP_MESSAGE`, `POP_QR`, `POP_LINK1`, `POP_LINK1_LABEL`, `POP_LINK2`, `POP_LINK2_LABEL`, `POP_WIDTH`, `POP_QR_SIZE`, `POP_MARGIN`, `POP_CORNER`, `POP_TIMEOUT`, `POP_TOPMOST`, and `POP_BORDERLESS`.

This keeps user content out of generated script source and lets each backend remain independently inspectable.

### Windows

`windows.tps1` builds a WPF window, decodes the base64 image in memory, places it against `SystemParameters.WorkArea`, opens links through Windows, and optionally starts a dispatcher timer.

### macOS

`macos.tjs` is executed by `osascript -l JavaScript`. It constructs an `NSPanel`, `NSImageView`, AppKit text/button controls, uses `NSWorkspace` for URI dispatch, and positions against the visible screen frame.

### Linux

`linux.tsh` verifies YAD, creates a private temporary directory, decodes the QR to a temporary PNG, invokes YAD, and removes the temporary data with `trap`. Link button exit codes are returned to Python as URI lines, which Python opens through the registered desktop handler.

## Validation and errors

URIs must include a scheme. Numeric size/margin arguments must be greater than zero; `--timeout`, when supplied, must also be positive. Invalid CLI/configuration input is reported by argparse with exit status 2.

Native backend failures are intentionally recoverable: Python attempts Tk next. Tk initialization failure is terminal.

## Testing and coverage

Tests live in `tests/test_python -m tools.persienne`. Run:

```bash
python -m pytest -q
python -m coverage run -m pytest -q
python -m coverage report --fail-under=90
```

The test suite covers CLI parsing/validation, demo configuration, resource loading, environment serialization, native backend success/failure behavior, backend selection/fallback, URI dispatch, and Tk-independent helper behavior. Native UI rendering itself should additionally receive smoke tests on Windows, macOS, and Linux desktops because a headless CI host cannot prove platform GUI behavior.

## Deployment

Distribute `tools/persienne/core.py` together with the entire `tools/persienne/templates/` directory. If packaging into another installer or archive, preserve the relative layout because resource resolution is based on `Path(__file__)`.
