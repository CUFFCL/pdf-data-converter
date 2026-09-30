# Supplemental binary notices

These upstream notices keep their original terms; the project's MIT license
does not replace them. Retrieved or copied on 2026-09-30.

| File | Origin |
|---|---|
| `tkdnd-license.terms` | https://github.com/petasis/tkdnd/blob/master/license.terms (tkdnd 2.10.2 bundled by tkinterdnd2) |
| `Roboto-LICENSE.txt` | https://github.com/googlefonts/roboto/blob/main/LICENSE |
| `OpenSSL-LICENSE.txt` | https://github.com/openssl/openssl/blob/openssl-4.0.2/LICENSE.txt (version reported by installed cryptography) |
| `Python-LICENSE.txt` | Installed Python 3.12.10 `LICENSE.txt`, including its third-party notices |
| `Tcl-license.terms` | https://github.com/tcltk/tcl/blob/core-8-6-15/license.terms |

Roboto-Regular.ttf and Roboto-Medium.ttf retain the embedded attribution:
Copyright 2011 Google Inc. All Rights Reserved. Their embedded license is
Apache License 2.0. The fonts are bundled unchanged.

The spec also collects installed package metadata (including PDFium's
`BUILD_LICENSES`) and Tk's bundled notice. It writes readable notices into
`dist/THIRD_PARTY_NOTICES/`; distribute that directory with the executable.
Review these files and versions again when changing build dependencies.
