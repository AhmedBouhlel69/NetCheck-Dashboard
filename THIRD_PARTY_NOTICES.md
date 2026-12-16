# Third-party notices

## App and device icons

NetCheck stores the icon paths and metadata in `netcheck/static/brand-icons.js` and
`netcheck/static/icons/*.svg`. It draws them locally, scaling and colouring them for the tiles.
Brand names and logos belong to their respective owners. NetCheck uses them for identification.
Their appearance does not imply endorsement.

### Simple Icons

[Simple Icons 16.40.0](https://github.com/simple-icons/simple-icons/tree/16.40.0) supplies
brand outlines, names and colours. The collection is available under
[CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/).
The following included logos have individual attribution terms.

| Logo and source | Licence |
|---|---|
| [Android, Google](https://partnermarketinghub.withgoogle.com/brands/android/visual-identity/visual-identity/logo-lock-ups) | [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/) |
| [Debian, Debian Project](https://www.debian.org/logos) | [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/) including the bundled Debian path |
| [Vivaldi, Vivaldi Technologies](https://vivaldi.com/press/) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |

### SVG Logos

Full-colour paths, including Google, Microsoft and AWS, come from
[SVG Logos by Gil Barbara](https://github.com/gilbarbara/logos) via
[@iconify-json/logos 1.2.21](https://www.npmjs.com/package/@iconify-json/logos/v/1.2.21)
under [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/).

### Bootstrap Icons

[Bootstrap Icons 1.13.2](https://github.com/twbs/icons/tree/v1.13.2) supplies additional
marks including Amazon, Xbox and LinkedIn, along with the service category pictograms.

```text
The MIT License (MIT)

Copyright (c) 2019-2024 The Bootstrap Authors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
```

## Python dependencies (installed from `requirements.txt`, not bundled)

FastAPI, Uvicorn, Pydantic, Requests, NumPy, pandas, psutil, scikit-learn, and optionally SHAP. Each is distributed
under its own permissive license (MIT, BSD or Apache-2.0); see the respective projects.
