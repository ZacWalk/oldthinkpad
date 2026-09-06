# OldThinkPad

[OldThinkPad](https://oldthinkpad.com) is a service and restoration reference for vintage IBM portables and their docks, from the PS/2 P70 to the ThinkPad 770 family.

![OldThinkPad home page](screenshot.png)

Find a machine by model or machine type, look up a [FRU](https://oldthinkpad.com/fru) or [numeric error code](https://oldthinkpad.com/error-codes), or open the cited page in the [IBM manual library](https://oldthinkpad.com/library). The home page features a working 701C butterfly keyboard; the [3D workbench](https://oldthinkpad.com/models) lets you explore the other machines.

## Run locally

From this directory on Windows:

```powershell
.\dd.ps1 run            # create .venv on first run, serve http://localhost:8083
.\dd.ps1 test           # run regression tests (web/tests/)
.\dd.ps1 format --check # check Python formatting with Black (web/ and tools/)
```

To deploy to the `oldthinkpad` App Engine project, use `.\dd.ps1 deploy`.

## Maintain the references

Every machine reference is generated from IBM's own documents. Run `.\dd.ps1 gen` after changing the specifications, the PDF library or the generator; [service references](docs/service-references.md) explains how pages are built and where each kind of change belongs.

- [Specifications](golden.csv) are built by [build_golden.py](tools/build_golden.py) from survey data, IBM records and cited corrections.
- [The source map](tools/partsgen/sources.py) lists the manual chapters and PSREF sheets behind each machine.
- [Library metadata](web/data/library_documents.json) describes the PDFs, covered machines and download aliases.
- [Model maintenance](docs/models.md) covers source measurements, the renderer and checking 3D changes.
- [Flask routes and machine catalogue](web/main.py) and [site regression tests](web/tests/) define and check the public pages, links and lookups.
