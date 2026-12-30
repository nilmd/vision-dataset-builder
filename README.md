# Vision Dataset Builder

A local-first visual workspace for building and curating computer vision datasets from public image collections and your own photographs.

**Version 0.1.0 — MVP.** Build a project, acquire a focused dataset subset, review the actual images, edit annotations and provenance, assign reproducible splits, and export a ready-to-process collection. The first supported catalog is Google Open Images V7, accessed through FiftyOne.

## Why this project?

Creating a custom dataset should start with the actual available data, not a rigid list of captions that may be impossible to match. Vision Dataset Builder separates acquisition, curation, annotation, and validation, making the same workflow useful for classification, image generation, visual research, and other computer vision projects.

## Quick start

Requirements: Python 3.11 or 3.12 recommended (check FiftyOne's platform compatibility), Node.js 22.12+ and npm. On macOS, use a native ARM64 Python on Apple Silicon. Keep both services bound to the loopback interface.

Clone the repository:

```bash
git clone https://github.com/nilmd/vision-dataset-builder.git
cd vision-dataset-builder
```

**Terminal 1 — backend:**

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r backend/requirements-openimages.txt
python -m uvicorn vdb.api:app --app-dir backend --host 127.0.0.1 --port 8000
```

For local image uploads without FiftyOne, install `backend/requirements.txt` instead. FiftyOne includes additional dependencies and a local database service, and its installation may vary by operating system. On Windows, activate the virtual environment with `.venv\Scripts\activate`.

**Terminal 2 — frontend:**

```bash
cd vision-dataset-builder/frontend
npm ci
npm run dev
```

Open [http://127.0.0.1:5173](http://127.0.0.1:5173). The backend exposes local API documentation at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).

## Architecture

```mermaid
flowchart TB
    U["User / researcher"] --> F
    subgraph CLIENT["Frontend · React + TypeScript + Vite"]
      F["Project workspace"]
      F --> G["Image explorer & review"]
      F --> A["Import configuration"]
      F --> E["Split & export"]
    end
    G --> API
    A --> API
    E --> API
    subgraph BACKEND["Backend · Python + FastAPI"]
      API["REST API"]
      API --> J["Background import worker"]
      API --> C["Curation & rights validation"]
      API --> S["Seeded split assignment"]
      API --> X["Manifest + ZIP exporter"]
      J --> FO["FiftyOne adapter"]
      J --> P["Pillow image validation & thumbnails"]
    end
    FO --> OI["Google Open Images V7"]
    FO --> Z["FiftyOne Zoo cache"]
    P --> FS["Local originals + previews"]
    C --> DB["SQLite project database"]
    J --> DB
    S --> DB
    X --> DB
    X --> FS
    X --> OUT["ZIP · images by split · CSV · JSONL"]
```

The frontend never calls Open Images or FiftyOne directly. Import requests create a persistent job and return immediately; a single background worker downloads the subset and imports its samples into the local workspace. The UI polls job state and refreshes the explorer. FiftyOne manages its own Dataset Zoo cache (and its internal MongoDB service where applicable); SQLite is the application source of truth for projects, image metadata, review decisions and jobs.

### Technology stack

| Layer | Technology | Responsibility |
|---|---|---|
| Frontend | React 19, TypeScript, Vite | Responsive dataset explorer, project navigation and review workflow |
| UI | Tailwind CSS 4, Geist, Lucide | Visual system, typography and icons |
| API | Python, FastAPI, Pydantic, Uvicorn | Validation, project operations, import jobs and exports |
| Acquisition | FiftyOne Dataset Zoo | Reproducible, class-filtered Open Images V7 subsets |
| Storage | SQLite, local filesystem | Persistent metadata, original files, cached thumbnails and decisions |
| Images | Pillow | Decode validation, dimensions, EXIF-aware thumbnail creation and SHA-256 deduplication |
| Testing | Python unittest, FastAPI TestClient, Vitest, TypeScript | Backend integration tests and frontend logic/build validation |

No paid AI API, external database server configured by the user, cloud deployment, or authentication is required. The MVP does not train models or generate captions automatically.

## Workflow

1. **Create a project.** Each project has its own image set and review state.
2. **Acquire.** Choose Open Images V7 or upload local JPEG, PNG or WebP files. Set the source split, image count (1–500 per import), reproducible seed and optional class filters. Empty classes means an unfiltered sample. Open Images class names must match the Dataset Zoo vocabulary, e.g. `Cat, Bicycle, Apple`. The requested count is a maximum, not a guaranteed class balance.
3. **Curate.** Browse cached previews and filter pending, accepted or rejected images. Review the real image; accept or reject it and proceed to the next. Exact duplicate bytes and repeated source identifiers are skipped per project.
4. **Annotate.** Edit the category and caption to describe what the image actually contains. Imported Open Images detection and classification labels are preserved as metadata, not treated as captions.
5. **Verify rights (optional for export).** Review the original source, author, license and supporting evidence. Mark rights verified only after checking that your intended use is permitted. An accepted image is not automatically rights-approved.
6. **Split (optional).** Assign exact counts for train, validation and test using a seeded shuffle over accepted image IDs. Source splits are recorded separately and do not determine the new dataset's split. The MVP checks exact duplicates, not near-duplicates or group leakage.
7. **Export.** Download a ZIP of accepted images only, with their metadata. At least one accepted image is required; missing annotations, usage-rights metadata, rights verification, and split assignments do not block export. Unassigned images are placed in `images/unassigned/`.

### Example pilot: 48 images

- Import up to 150 diverse candidates from the Open Images validation split.
- Select 48 images after reviewing quality, relevance, content diversity and usage rights.
- Assign 40 training and 8 validation images (0 test).
- Write captions based on the selected images.
- Export and adapt the generic manifest to the downstream training pipeline.

The first Open Images import may download annotation files in addition to the requested media. The Dataset Zoo may return fewer images, and class combinations do not guarantee balanced categories. For balanced acquisition, import several targeted class subsets into the same project. Repeated source IDs are deduplicated.

### Provenance and rights

Open Images V7's published metadata contains original image identifiers, landing URLs, authors and license information. The adapter streams the official CSV to match selected IDs when metadata is enabled. The validation split is the recommended starting point. The train metadata file is large, so the UI disables metadata fetching by default for train imports. If metadata is unavailable, the source ID is retained and rights must be checked manually. The system never marks a license as verified based on dataset membership.

Open access does not imply unrestricted use. Consult the original source and record evidence of the rights for your specific use, including any downstream model training, redistribution, or commercial use. The project is not a legal verification service.

- [Open Images V7 official download and metadata](https://storage.googleapis.com/openimages/web/download_v7.html)
- [FiftyOne Open Images integration](https://docs.voxel51.com/integrations/open_images.html)
- [FiftyOne Dataset Zoo: Open Images V7](https://docs.voxel51.com/dataset_zoo/datasets/open_images_v7.html)

### Troubleshooting FiftyOne imports

If importing FiftyOne raises `ImportError: cannot import name 'ExecutionContext' from 'graphql.execution'`, install the Open Images requirements again in the project virtual environment. The requirements constrain `graphql-core` to the compatible 3.2 series. Then verify the import before restarting the backend:

```bash
./.venv/bin/python -m pip install -r backend/requirements-openimages.txt
./.venv/bin/python -c "import fiftyone; import fiftyone.zoo; print(fiftyone.__version__)"
./.venv/bin/python -m pip check
```

If another dependency fails to import, the import job now reports its original error rather than assuming FiftyOne is missing.

## Repository structure

```text
vision-dataset-builder/
├── backend/
│   ├── vdb/
│   │   ├── api.py           # FastAPI routes and local request validation
│   │   ├── store.py         # SQLite, image processing, splits and export
│   │   └── openimages.py    # FiftyOne acquisition and import worker
│   ├── tests/
│   ├── requirements.txt
│   ├── requirements-openimages.txt
│   └── requirements-dev.txt
├── frontend/
│   ├── src/
│   │   ├── main.tsx         # Project workspace and image review
│   │   ├── api.ts           # Typed API client and utilities
│   │   ├── api.test.ts
│   │   └── style.css
│   ├── package.json
│   └── vite.config.ts
├── data/                   # Private, generated at runtime; ignored by Git
└── README.md
```

### Data model

```mermaid
erDiagram
    PROJECT ||--o{ IMAGE : contains
    PROJECT ||--o{ IMPORT_JOB : launches
    PROJECT {
        string id PK
        string name
        string description
    }
    IMAGE {
        string id PK
        string project_id FK
        string source_id
        string sha256
        string status
        string split
        string caption
        bool rights_verified
    }
    IMPORT_JOB {
        string id PK
        string project_id FK
        string status
        string config
        int imported
        int processed
    }
```

### Export format

```text
vision-dataset.zip
├── images/
│   ├── train/
│   ├── validation/
│   ├── test/
│   └── unassigned/
├── manifest.csv
├── metadata.jsonl
└── project.json
```

The manifest includes image ID, category, new split, relative filename, caption, dataset source/source ID/source split, source URI, author, license, rights evidence, rights verification, SHA-256, dimensions and source labels. Unassigned images retain an empty split value in the manifest, and unknown or unverified rights are preserved as recorded, not inferred or approved. Original bytes are retained; only previews are resized. The generic CSV is not tied to FeltDiffusion or any single training framework. Captioning models and framework-specific exporters can be added later.

### REST API

| Method | Path | Purpose |
|---|---|---|
| GET / POST | `/api/projects` | List or create projects |
| GET | `/api/projects/{id}/images` | Search, filter and paginate images |
| POST | `/api/projects/{id}/upload` | Import local image bytes |
| POST | `/api/projects/{id}/imports` | Queue an Open Images subset import |
| GET | `/api/projects/{id}/jobs` | Import progress and status |
| PATCH | `/api/images/{id}` | Review, metadata and rights updates |
| GET | `/api/images/{id}/preview` | Cached preview |
| GET | `/api/images/{id}/original` | Original image |
| POST | `/api/projects/{id}/splits` | Assign exact seeded split counts |
| GET | `/api/projects/{id}/export` | Download accepted dataset |

## Development and verification

```bash
# From the repository root, with the virtual environment activated
pip install -r backend/requirements-dev.txt
PYTHONPATH=backend python -m unittest discover -s backend/tests -v

cd frontend
npm ci
npm test
npm run build
```

The backend tests use temporary workspaces, real generated image bytes and a simulated acquisition adapter (no network or FiftyOne required). They test import jobs, metadata, duplicate prevention, review, split validation, rights metadata validation and ZIP export without rights or split prerequisites. Frontend tests validate the split-count helper and the production build type-checks the UI.

**Verification status:** Backend integration tests and frontend tests/build passed in the development environment. The actual FiftyOne/Open Images download and interactive browser workflow have not yet been verified end to end; test a small 5–10-image validation subset before downloading 150 candidates.

## Roadmap

- [x] Local project workspace, image explorer, metadata editing and data export
- [x] Open Images V7 adapter and background import job
- [x] Exact duplicate detection, rights verification and seeded split assignment
- [ ] Live Open Images integration and platform compatibility tests
- [ ] Dataset adapters for COCO and other authorized image collections
- [ ] Batch metadata editing and per-class quotas
- [ ] Automatic captions and visual-language model assisted review (optional)
- [ ] Semantic retrieval with CLIP/SigLIP, perceptual deduplication and quality filters
- [ ] Group-aware splitting and leakage diagnostics
- [ ] Embedding visualization and active learning
- [ ] Export presets for Hugging Face Datasets, COCO and generative-model training

## Security and privacy

This MVP is designed for one user on one local machine. The backend and frontend listen on loopback and validate request origins/hosts. There is no authentication or production hosting layer: do not expose these servers publicly or use them as a shared workspace. The local database and original files are stored under `data/` (override with `VDB_DATA_DIR`). Back up this directory. FiftyOne maintains an additional download cache outside the project. Images and metadata never belong in the repository.

## License

The application code license is pending selection by the repository owner. Dataset contents retain their respective licenses and are not licensed by this repository.
