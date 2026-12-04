# Resistor Reader

Reads through-hole resistors from a camera looking down at a printed 0.25"
checkerboard: resistance and tolerance from the colour bands (4- and 5-band),
an estimated power rating from body size, and rejection of parts that are not
resistors. Each part is sent to a sorting bin: its value, `REJECT: not a
resistor`, or `REVIEW: check by hand` when the reading is not confident.

It runs on a Raspberry Pi 3 (numpy, OpenCV and onnxruntime only), on a
desktop, or entirely in a browser page that handles several cameras at once.

## How it works

1. **Board** (`resistor_reader/board.py`): find the checkerboard and warp the
   frame to a top-down canvas at exactly 10 px/mm (51.2 mm square). Optional
   lens calibration (`calibrate.py`); optical-flow tracking between frames.
2. **PartNet** (`model.py`): MobileNetV3-Small on the canvas at 256 px. Says
   whether a resistor is there and outlines its body and leads.
3. **Measurement** (`measure.py`): body axis, ends, length and diameter from
   the outline. Size picks the nearest power rating (`catalog.POWER_SIZES`).
4. **Band strip** (`strip.py`): a straightened strip along the body, sampled
   from the original camera frame at full resolution and divided by the
   board's white so lighting colour cancels out.
5. **BandNet**: reads a colour (12 colours or "none") for each of 5 band
   slots in reading order, from the strip in both directions.
6. **Decode** (`decode.py`): scores every stocked code (5,464 E24 4-band and
   E96/E24 5-band codes, 1 Ω to 10 MΩ) and keeps the most likely one, so it
   never returns a value that does not exist.

`catalog.py` is the single source of truth for colours, the E-series, valid
codes, tolerance bands, body sizes per power rating, look-alike parts and the
sorting rules.

## Setup

Print `board.pdf` at 100 % scale (squares must measure exactly 6.35 mm) and
tape it flat. Mount the camera looking straight down, **close enough that the
squares are about 60-100 pixels wide** (roughly 10 px/mm): the colour bands are
only about 0.6 mm wide. Check with:

```bash
python tools/check_camera.py
```

### Raspberry Pi 3

Use the 64-bit Raspberry Pi OS (onnxruntime has no 32-bit ARM wheels).

```bash
pip install -r requirements-pi.txt
python -m resistor_reader.live --camera 0 --headless      # print readings
python -m resistor_reader.live --camera 0 1               # two USB cameras, with a window
python -m resistor_reader.live --picamera                 # Pi camera module
```

Copy `resistor_reader/`, `models/res_parts.onnx` and `models/res_bands.onnx`
to the Pi. A reading is printed once it agrees on 3 frames in a row.

Expected speed on a Pi 3, extrapolated from single-thread timings on a Mac
(not measured on a Pi): about 130-200 ms per tracked frame, so roughly 5-7
readings per second with one camera and half that with two. A full board
detection (every 30 frames, or when the board moves) takes about 0.4-0.6 s.
The Pi 3's single USB 2.0 bus limits it to about two USB cameras at 1280x720.

### Browser (any number of cameras)

`web/resistor_reader.html` contains both models and runs the whole pipeline
in the browser (about 40 ms per frame on a laptop). Open it, click **Allow
cameras**, then **Add all cameras**. Safari only allows cameras on
`https://` or `http://localhost` pages, so serve the folder locally:

```bash
python -m http.server 8765 --directory web
```

and open http://localhost:8765/resistor_reader.html. Rebuild the page after
retraining with `python tools/build_web.py`. The page is too heavy for a Pi 3.

## Training

Everything is trained on rendered data: resistors with realistic band
layouts and paint variation (carbon and metal film, 1/8 W to 2 W), look-alikes
(glass and rectifier diodes, colour-banded inductors, capacitors, LEDs, wire),
and a simulated cheap camera (tilt, lens distortion, blur, noise, JPEG,
colour casts, glare).

```bash
python -m resistor_reader.make_data --out data/res_train --n 24000
python -m resistor_reader.make_data --out data/res_test_normal --n 400 --frames --heavy-frac 0 --seed 99
python -m resistor_reader.make_data --out data/res_test_heavy --n 400 --frames --heavy-frac 1 --seed 98
python -m resistor_reader.train --stage parts --data data/res_train --out models/res_parts.pt
python -m resistor_reader.train --stage bands --data data/res_train --out models/res_bands.pt --epochs 12 --batch 64
python -m resistor_reader.export
python -m resistor_reader.benchmark --data data/res_test_normal data/res_test_heavy
python -m unittest discover -s tests -q
```

## Results (rendered test frames, 400 per condition)

From `results/resistor_benchmark.md`:

| | Normal | Heavy blur / glare / colour casts |
|---|---|---|
| Board found | 99.5 % | 100 % |
| Resistors recognised | 95.1 % | 90.6 % |
| Value read exactly (resistance and tolerance) | 84.6 % | 59.4 % |
| Individual bands right | 95.4 % | 84.1 % |
| Power rating right | 89.5 % | 76.4 % |
| Auto-binned and right | 82.2 % | 48.9 % |
| Right when auto-binned (precision) | 98.7 % | 93.1 % |
| Non-resistors rejected | 90.4 % | 91.1 % |
| Non-resistors put in a value bin | 0.9 % | 0 % |
| Sent to REVIEW | 12.0 % | 31.8 % |

These are synthetic images only. Real resistors have not been tested yet;
expect lower accuracy until the models are fine-tuned on photos of real
parts. The hardest confusions are brown/red/orange and gold/brown, and
colour-banded axial inductors look very like resistors.

## Files

| File | Purpose |
|---|---|
| `resistor_reader/catalog.py` | Colours, E-series, valid codes, power sizes, sorting rules |
| `resistor_reader/board.py` | Checkerboard detection, rectification, tracking, lens undistortion |
| `resistor_reader/infer.py` | Torch-free runtime: frame -> value, tolerance, power, bin |
| `resistor_reader/live.py` | Live reading from one or more cameras (Pi or desktop) |
| `resistor_reader/measure.py`, `strip.py`, `decode.py` | Body measurement, band strip, code decoding |
| `resistor_reader/render.py`, `sim.py`, `make_data.py` | Synthetic parts, camera simulator, dataset writer |
| `resistor_reader/model.py`, `train.py`, `export.py` | Networks, training, ONNX export |
| `resistor_reader/benchmark.py` | Accuracy and timing on raw camera frames |
| `web/template.html`, `tools/build_web.py` | Browser version (multi-camera) |
| `calibrate.py`, `make_board.py`, `tools/check_camera.py` | Lens calibration, printable board, camera check |
