# Third-party files

Dana's own code is under the [GNU AGPL v3.0](LICENSE) (the example add-ons and the Raycast extension: MIT, see the README). These files in the repository come from other projects, under their own licenses:

| Files | What | License |
|---|---|---|
| `android/app/src/main/res/font/inter_*.ttf` | [Inter](https://github.com/rsms/inter) | SIL Open Font License 1.1 |
| `android/*/src/main/res/font/dm_mono_regular.ttf` | [DM Mono](https://github.com/googlefonts/dm-mono) | SIL Open Font License 1.1 |
| `android/*/src/main/res/font/instrument_serif_*.ttf` | [Instrument Serif](https://github.com/Instrument/instrument-serif) | SIL Open Font License 1.1 |
| `server/static/vendor/fonts/figtree-*.woff2` | [Figtree](https://github.com/erikdkennedy/figtree) (the web app's typeface) | SIL Open Font License 1.1 |
| `server/static/vendor/fonts/roboto-flex-*.woff2` | [Roboto Flex](https://github.com/googlefonts/roboto-flex) (the dashboards' typeface) | SIL Open Font License 1.1 |
| `server/static/vendor/fonts/noto-sans-hebrew.woff2` | [Noto Sans Hebrew](https://github.com/notofonts/hebrew) (the web app's Hebrew) | SIL Open Font License 1.1 |
| `server/static/vendor/lucide.min.js` | [Lucide](https://github.com/lucide-icons/lucide) icons, v0.460.0 | ISC |
| `android/app/src/main/res/drawable/ic_live_*.xml` | [Lucide](https://github.com/lucide-icons/lucide) icons (v0.460.0), converted to Android vector drawables | ISC |
| `server/static/vendor/marked.min.js` | [marked](https://github.com/markedjs/marked) Markdown parser, v12.0.2 | MIT |
| `server/static/vendor/qrcode.js` | [qrcode-generator](https://github.com/kazuhikoarase/qrcode-generator) QR code generator by Kazuhiko Arase, v1.4.4 | MIT |
| `server/static/vendor/purify.min.js` | [DOMPurify](https://github.com/cure53/DOMPurify) HTML sanitizer, v3.4.18 | MPL-2.0 or Apache License 2.0 |
| `android/app/src/wake/assets/wakeword/melspectrogram.onnx`, `embedding_model.onnx` | [openWakeWord](https://github.com/dscripka/openWakeWord) feature models | Apache License 2.0 |

`android/app/src/wake/assets/wakeword/hey_dana.onnx` is Dana's own "Hey Dana" model, trained with openWakeWord's training pipeline. That pipeline's public training data comes with its own terms. openWakeWord publishes its own pretrained models under CC BY-NC-SA 4.0 for this reason, so treat this model as non-commercial, or train your own.

Libraries pulled in at build time (Python packages in `server/requirements.txt`, pinned in `server/requirements.lock`; Gradle dependencies, npm packages) keep their own licenses and are not copied into the repository. Note among the Python packages: [mutagen](https://github.com/quodlibet/mutagen) (audio metadata, used for call recordings' durations) is **GPL-2.0-or-later**; it is installed alongside Dana, not bundled in this repository, but an image you distribute that contains it carries that license's terms for it.
