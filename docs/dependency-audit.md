# Dependency audit · December 11, 2026

PyPI and OSV returned zero known advisories for all 21 packages in Narwal’s
Python 3.13 development environment. Pinning the eight direct dependencies to
their declared minimums and independently resolving the latest compatible
versions produced identical package lists on Linux x86-64. Every installed
distribution, including transitive dependencies, received a result from both
services.

| Environment | Python | Packages audited | Advisory findings |
| --- | --- | ---: | --- |
| Standalone client | 3.12 | 4 | None |
| Runtime and development, minimum and latest | 3.13 | 21 each | None |
| CI advisory tool and dependencies | 3.13 | 28 | None |
| Home Assistant 2026.11.0 with Narwal and camera dependencies | 3.14 | 108 | Four for orjson |
| Home Assistant 2026.12.2 with Narwal and camera dependencies | 3.14 | 109 | Four for orjson |

## Home Assistant

Both releases require `orjson==3.13.0`. PyPI lists no fixed release for the
four open advisories. Closing these findings requires a patched version that
resolves under Home Assistant’s constraints. [PyPI release metadata](https://pypi.org/pypi/orjson/3.13.0/json) · [PYSEC-2026-4403](https://osv.dev/vulnerability/PYSEC-2026-4403) · [PYSEC-2026-4404](https://osv.dev/vulnerability/PYSEC-2026-4404) · [PYSEC-2026-4405](https://osv.dev/vulnerability/PYSEC-2026-4405) · [PYSEC-2026-4406](https://osv.dev/vulnerability/PYSEC-2026-4406)

Home Assistant 2026.11.0 also pins PyAV 19.0.0 for streaming. PyPI yanked that
release for a double free when decoding audio with custom channel layouts.
Home Assistant 2026.12.2 uses PyAV 19.0.2. [PyAV yank notice](https://pypi.org/pypi/av/19.0.0/json) · [2026.12.2 stream manifest](https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/components/stream/manifest.json)

## CI tools

All six action references resolve to the commits for their published releases.
GitHub and OSV returned no direct action advisories. OSV reported the following
matches for production packages recorded in the Node actions’ release lockfiles.
The four lockfiles contain 32 distinct advisories. Counts below are per action.

| Action release | Packages matched | Advisory matches |
| --- | --- | ---: |
| actions/checkout v7.0.1 | undici 6.27.0 | 11 |
| actions/setup-python v7.1.0 | fast-xml-parser 5.11.2, minimatch 10.2.5, undici 6.29.0 | 9 |
| release-drafter/release-drafter v7.11.0 | minimatch 10.2.6 | 2 |
| nick-fields/retry v4.0.0 | @fastify/busboy 2.1.0, undici 5.28.2, uuid 8.3.2 | 24 |

The pinned HACS and Hassfest actions fetch container images by moving tags.
Grype 0.122.1 scanned the Linux amd64 images those tags resolved to on the
audit date. HACS had 252 package/advisory matches (24 rated critical) and
Hassfest had 22 (11 rated high). Counts can include aliases or multiple copies
of a package.

| Image | Linux amd64 manifest digest |
| --- | --- |
| ghcr.io/hacs/action:main | `sha256:252e657a579162691554d622da16eef0b35c1dcc25f689ad862b2cd0189a653e` |
| ghcr.io/home-assistant/hassfest:latest | `sha256:64b49931106a5012aff1e03d71538719be496eec2805356a1153b876634b273c` |

The Gitleaks 8.30.1 Linux x64 archive matched the published SHA-256.
`govulncheck -mode=binary` matched symbols for 77 advisories in the executable
(52 in Go 1.24.11 and 25 in five bundled modules). It also reported one
module-level finding without a matching symbol. These counts describe binary
contents. Reachability depends on the operation and input. [Gitleaks release](https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1) · [Go vulnerability database](https://pkg.go.dev/vuln/)

## Verification

- All 401 tests passed with warnings treated as errors on Python 3.13 in both
  clean development environments. Ruff passed, and the standalone client,
  decoder and map renderer imported on Python 3.12.
- Both Home Assistant releases loaded and unloaded a Narwal config entry under
  their published constraints. A loopback WebSocket server supplied a synthetic
  map. All seven entity platforms registered and each map camera returned a
  decodable 32 × 32 PNG.
- The strict CI advisory command passed locally. The workflow runs on pull
  requests and weekly. Monthly Dependabot updates cover pip and GitHub Actions.
  Actionlint passed, and Gitleaks scanned all 44 commits with zero leaks.
