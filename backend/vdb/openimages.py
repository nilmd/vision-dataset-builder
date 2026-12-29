"""FiftyOne Dataset Zoo adapter; commercial-use rights are never inferred."""
from __future__ import annotations
import csv
import io
import urllib.request
from pathlib import Path

METADATA_URLS = {
    "validation":"https://storage.googleapis.com/openimages/2018_04/validation/validation-images-with-rotation.csv",
    "test":"https://storage.googleapis.com/openimages/2018_04/test/test-images-with-rotation.csv",
    "train":"https://storage.googleapis.com/openimages/2018_04/train/train-images-boxable-with-rotation.csv",
}


def source_metadata(split, ids):
    """Stream official metadata and retain only records for the downloaded subset."""
    remaining=set(ids); result={}
    request=urllib.request.Request(METADATA_URLS[split],headers={"User-Agent":"VisionDatasetBuilder/0.1"})
    with urllib.request.urlopen(request,timeout=30) as response:
        for record in csv.DictReader(io.TextIOWrapper(response,encoding="utf-8-sig",newline="")):
            image_id=record.get("ImageID")
            if image_id in remaining:
                result[image_id]=record;remaining.remove(image_id)
                if not remaining:
                    break
    return result


def acquire(config, job_id):
    """Yield paths, source IDs, annotations and original metadata from Open Images."""
    try:
        import fiftyone as fo
        import fiftyone.zoo as foz
    except ModuleNotFoundError as exc:
        if exc.name == "fiftyone":
            raise RuntimeError("Install backend/requirements-openimages.txt to enable Open Images imports.") from exc
        raise RuntimeError(f"FiftyOne dependency is missing: {exc}. Check the backend virtual environment.") from exc
    except ImportError as exc:
        raise RuntimeError(f"FiftyOne initialization failed: {exc}. Check backend/requirements-openimages.txt and run pip check.") from exc
    dataset=None
    name="vdb-"+job_id
    try:
        dataset=foz.load_zoo_dataset("open-images-v7", split=config["split"],
            label_types=["detections","classifications"], classes=config["classes"] or None,
            max_samples=config["max_samples"], shuffle=True, seed=config["seed"],
            num_workers=2, dataset_name=name)
        samples=[]
        for sample in dataset:
            filepath=Path(sample.filepath)
            image_id=filepath.stem
            labels=set()
            for field in sample.field_names:
                value=sample[field]
                if isinstance(value,fo.Detections):
                    labels.update(d.label for d in value.detections if d.label)
                elif isinstance(value,fo.Classifications):
                    labels.update(c.label for c in value.classifications if c.label)
                elif isinstance(value,fo.Classification) and value.label:
                    labels.add(value.label)
            samples.append((filepath,image_id,sorted(labels)))
        # The train metadata file is exceptionally large, so fetching it is opt-in.
        metadata={}
        warning=""
        if config["fetch_metadata"] and samples:
            try:
                metadata=source_metadata(config["split"],[item[1] for item in samples])
            except Exception:
                warning="Source metadata unavailable; verify rights manually."
        elif not config["fetch_metadata"]:
            warning="Source metadata was not requested; verify rights manually."
        for filepath,image_id,labels in samples:
            record=metadata.get(image_id,{})
            yield filepath,{"source":"open-images-v7","source_id":image_id,
                "source_split":config["split"],"labels":labels,"author":record.get("Author",""),
                "license":record.get("License",""),"source_uri":record.get("OriginalLandingURL","")},warning
    finally:
        if dataset is not None:
            # Remove temporary FiftyOne database records; the Dataset Zoo cache remains reusable.
            fo.delete_dataset(name)


def run_import(store, job, provider=acquire):
    imported=processed=skipped=0; warning=""
    store.update_job(job["id"],status="running",message="Downloading subset through FiftyOne…")
    try:
        for path,metadata,warning in provider(job["config"],job["id"]):
            processed+=1
            try:
                if path.stat().st_size>30*1024*1024:
                    raise ValueError("Image is too large")
                result=store.add_image(job["project_id"],path.read_bytes(),path.name,**metadata)
                imported+=int(result is not None)
                skipped+=int(result is None)
            except (OSError,ValueError):
                skipped+=1
            store.update_job(job["id"],processed=processed,imported=imported,
                             message=f"Imported {imported}; skipped {skipped}.")
        store.update_job(job["id"],status="completed",processed=processed,imported=imported,
                         message=f"Imported {imported} of {processed}; skipped {skipped}. {warning}".strip())
    except Exception as exc:
        store.update_job(job["id"],status="failed",message=str(exc)[:1000],processed=processed,imported=imported)
