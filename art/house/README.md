# The house on the home card

`scene.py` is the whole model, and `pack.py` cuts the rendered pictures for the card. Neither is part of the integration.

You need Python 3.13 with these packages. `bpy` is Blender 5.3.1 and takes about 800 MB:

```bash
python3.13 -m venv venv
venv/bin/pip install bpy==5.3.1 pillow numpy
```

Render everything, then cut it. With a fast graphics card this takes about 5 minutes:

```bash
OUT=$(mktemp -d)
JOBS=$(venv/bin/python -c "print(','.join(f'{v}:{l}' for v in ('base','nosolar','raya','cny','dee','mer','xmas') for l in ('day','dusk','night','grey')))")
venv/bin/python scene.py "$JOBS" 1600 48 "$OUT"
venv/bin/python pack.py "$OUT" ../../custom_components/tnb_calculator/frontend
```

- `scene.py` renders on a Mac's graphics card (Metal). For another one, change `METAL` in it.
- `pack.py` saves a whole house for each light, and for each variant only the part that differs. It fails when all pictures together are over 1.55 MB, or a cut part does not fit on the house.
- `pack.py` leaves `pictures.json` with the pictures. Move it here, and copy `paths.json` from the output folder. `tnb-house.js` has the numbers of both.
