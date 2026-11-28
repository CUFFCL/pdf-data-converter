# Security policy

PDF Data Converter opens PDF files from unknown sources, so parser and export
issues are treated as security bugs.

## Supported versions

| Version | Supported |
| --- | --- |
| 1.0.x (latest release and `main`) | Yes |
| Older builds | No, please update first |

## In scope

- A PDF that crashes, hangs or takes over the app in a way the worker-process
  isolation and **Cancel** do not contain.
- Cell text that ends up as a live formula in an exported `.xlsx` or `.csv`
  file while formula protection is on.
- An export that overwrites an existing file, or writes outside the folder
  you chose.
- Extracted document contents showing up in log files.
- Any network access by the application.

Problems in a dependency (pdfplumber, pdfminer.six, openpyxl, Tk) belong
upstream, but a report here is welcome when the app can work around them.

## Reporting a vulnerability

Please do **not** open a public issue. Use
[private vulnerability reporting](https://github.com/CUFFCL/pdf-data-converter/security/advisories/new)
on GitHub and include:

1. the version or commit you used, and your operating system;
2. the steps or a minimal PDF that reproduces the problem (remove anything
   confidential first);
3. what you expected and what happened.

You can expect a first reply within 7 days. Fixes are released as a patch
version, and reporters are credited in the advisory unless they ask not to be.
