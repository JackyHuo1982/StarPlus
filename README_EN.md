![StarPlus V1.1.0 HomeEdition Installer](site/public/banner.svg)

# StarPlus V1.1.0 HomeEdition Installer

**[Windows Family v1.1.0 · Android v1.1.0](CHANGELOG.md)**

[中文首页](README.md) · [User guide](site/guide/index.md) · [Architecture](site/architecture/index.md) · [Development](site/development/index.md) · [Release checklist](site/release/index.md)

[Windows update](site/guide/upgrade.md) · [Android update](site/guide/android-upgrade.md) · [Privacy](PRIVACY.md) · [Known limitations](KNOWN_ISSUES.md) · [SBOM](SBOM.spdx.json)

**Private review.** This source snapshot covers the Windows desktop app, the browser client and the independent Android app. Original project code is licensed under [Apache-2.0](LICENSE). See the [scope and notices](LICENSING.md). Family installers, personal records and production credentials are backed up separately in an encrypted offline archive.

**[Download the Windows and Android trial installers](https://github.com/JackyHuo1982/StarPlus-V1.1.0-HomeEdition-Installer/releases/latest)** with an authorized GitHub account. HomeEdition includes the [noncommercial teaching catalog](data/README.md) with 14,272 questions, 3,767 exam points and 12,100 knowledge nodes on first installation. The full Windows installer requires a new profile and defaults to loopback. Android trial code 13 migrates recognized trial catalogs only. See [installation](site/guide/install.md) and [backup](site/guide/backup.md). Clean starts empty. Online tutoring requires your own model credentials. Do not use them to upgrade a family installation.

## What students can do

Photograph one exercise or select a question on a full worksheet. Keep shared instructions and nested subquestions together. Read the solution one step at a time, ask for a simpler explanation, play speech or try another method. On Windows, selecting “完全理解” unlocks the next step. Saved exercises, common exam topics and the knowledge graph support later review.

[Watch a short crop demo](site/public/demo.mp4) · [Explore the learning flow](site/architecture/learning.md)

![Windows frontend with an original sample and simulated empty responses](site/public/crop.png)

## Choose a platform

- **Windows and H5** use the desktop service. A phone can pair as a camera, or a parent can authorize its browser for direct use. These are distinct flows.
- **Android** uses its own WebView, Java bridge, local data and verification logic. It does not require a running PC for independent use. New AI responses still require network access. The family snapshot does not automatically synchronize subsequent records.
- **Parents** configure visual perception, text solving, multimodal solving, embeddings and optional speech. Do not expose real credentials in issue reports.

## Follow the code

Start at [the Windows launcher](windows/bundle/launcher/starplus_launcher.py), then open [FastAPI](windows/bundle/app/apps/api/app/main.py), [the solver](windows/bundle/app/apps/api/app/api/v2_solve.py) and [the browser client](windows/bundle/app/apps/web/js/student.js). Under the default policy, solving and Haystack retrieval start concurrently after perception. Textbook-grounded mode waits for references. See the [sequence diagrams](site/architecture/solve.md), [endpoint index](site/development/api.md) and [database dictionary](site/development/database.md).

The [Android app](android/app/) has a separate build path. The [early MVP](legacy-mvp/) is for reference. See the [current architecture](site/architecture/index.md) for the installer edition. Review [build prerequisites](site/development/build.md) before attempting an application build.

## Preview the Chinese handbook

Use Node.js 24, Python 3.11+ and Chrome or Edge. After installing packages, run `npx playwright install chromium` if no browser is available.

```sh
npm ci --ignore-scripts
npm run docs:build
npm run docs:test
npm run docs:preview
```

Open the printed loopback URL with path `/StarPlus-V1.1.0-HomeEdition-Installer/`. Search locally or use the source map to inspect static references. No backend or model account is needed.

[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Change history](CHANGELOG.md) · [Third-party notices](THIRD_PARTY_NOTICES.md)
