"""FastAPI application for the local-only Vision Dataset Builder workspace."""
from __future__ import annotations
import os
import tempfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from typing import Literal
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request, Query
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask
from .store import Store, MAX_IMAGE_BYTES
from .openimages import run_import, acquire

class ProjectInput(BaseModel):
    name: str = Field(min_length=1,max_length=100)
    description: str = Field(default="",max_length=2000)

class ImportInput(BaseModel):
    split: Literal["train","validation","test"]="validation"
    classes: list[str]=Field(default_factory=list,max_length=30)
    max_samples: int=Field(default=150,ge=1,le=500)
    seed: int=Field(default=42,ge=0,le=2**31-1)
    fetch_metadata: bool=True

class ImagePatch(BaseModel):
    status: Literal["pending","accepted","rejected"] | None=None
    split: Literal["","train","validation","test"] | None=None
    category: str | None=Field(default=None,max_length=150)
    caption: str | None=Field(default=None,max_length=3000)
    author: str | None=Field(default=None,max_length=500)
    license: str | None=Field(default=None,max_length=500)
    source_uri: str | None=Field(default=None,max_length=2000)
    rights_evidence: str | None=Field(default=None,max_length=3000)
    rights_verified: bool | None=None

class SplitInput(BaseModel):
    train:int=Field(ge=0,le=50000)
    validation:int=Field(ge=0,le=50000)
    test:int=Field(ge=0,le=50000)
    seed:int=Field(default=42,ge=0,le=2**31-1)

def create_app(root=None,provider=acquire):
    store=Store(Path(root or os.environ.get("VDB_DATA_DIR","data")))
    executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix="vdb-import")
    @asynccontextmanager
    async def lifespan(app):
        yield
        executor.shutdown(wait=True,cancel_futures=False)
    app=FastAPI(title="Vision Dataset Builder",version="0.1.0",lifespan=lifespan)

    @app.middleware("http")
    async def local_only(req, call_next):
        host=req.headers.get("host","").lower()
        origin=req.headers.get("origin")
        allowed={"http://127.0.0.1:5173","http://localhost:5173","http://127.0.0.1:8000","http://localhost:8000"}
        if host.split(":")[0] not in {"127.0.0.1","localhost","testserver"} or (origin and origin not in allowed) or req.headers.get("sec-fetch-site")=="cross-site":
            return JSONResponse({"detail":"Only local workspace requests are permitted."},status_code=403)
        response=await call_next(req)
        response.headers["X-Content-Type-Options"]="nosniff"
        return response

    @app.exception_handler(KeyError)
    def not_found(req,exc): return JSONResponse({"detail":str(exc).strip("'")},status_code=404)
    @app.exception_handler(ValueError)
    def invalid(req,exc): return JSONResponse({"detail":str(exc)},status_code=400)

    @app.get("/api/health")
    def health(): return {"status":"ok","version":"0.1.0"}
    @app.get("/api/projects")
    def projects(): return store.projects()
    @app.post("/api/projects",status_code=201)
    def create_project(body:ProjectInput):
        if not body.name.strip(): raise ValueError("Project name is required")
        return store.create_project(body.name.strip(),body.description)
    @app.get("/api/projects/{pid}/images")
    def images(pid:str,status:Literal["all","pending","accepted","rejected"]="all",query:str="",offset:int=Query(0,ge=0),limit:int=Query(100,ge=1,le=500)):
        return store.images(pid,status,query,offset,limit)
    @app.post("/api/projects/{pid}/upload",status_code=201)
    async def upload(pid:str,request:Request,filename:str=Query(max_length=240)):
        chunks=[];size=0
        async for part in request.stream():
            size+=len(part)
            if size>MAX_IMAGE_BYTES: raise HTTPException(413,"Image exceeds 30 MiB")
            chunks.append(part)
        try:
            result=store.add_image(pid,b"".join(chunks),filename)
        except (OSError,ValueError) as exc:
            raise HTTPException(400,str(exc)) from exc
        return {"image":result,"duplicate":result is None}
    @app.post("/api/projects/{pid}/imports",status_code=202)
    def start_import(pid:str,body:ImportInput):
        config=body.model_dump()
        config["classes"]=[c.strip() for c in config["classes"] if c.strip()]
        if any(len(c)>150 for c in config["classes"]): raise ValueError("Invalid class name")
        job=store.new_job(pid,config)
        executor.submit(run_import,store,job,provider)
        return job
    @app.get("/api/projects/{pid}/jobs")
    def jobs(pid:str): return store.jobs(pid)
    @app.get("/api/images/{image_id}/preview")
    def preview(image_id:str):
        store.image(image_id)
        return FileResponse(store.media/f"{image_id}.preview.jpg",media_type="image/jpeg",headers={"Cache-Control":"private,max-age=3600"})
    @app.get("/api/images/{image_id}/original")
    def original(image_id:str):
        image=store.image(image_id)
        return FileResponse(store.media/f"{image_id}.{image['ext']}",filename=image["filename"])
    @app.patch("/api/images/{image_id}")
    def patch(image_id:str,body:ImagePatch): return store.update_image(image_id,body.model_dump(exclude_none=True))
    @app.post("/api/projects/{pid}/splits")
    def splits(pid:str,body:SplitInput): return store.assign_splits(pid,**body.model_dump())
    @app.get("/api/projects/{pid}/export")
    def export(pid:str):
        fd,name=tempfile.mkstemp(suffix=".zip",prefix="vdb-");os.close(fd);path=Path(name)
        try:
            store.export(pid,path)
        except BaseException:
            path.unlink(missing_ok=True);raise
        return FileResponse(path,media_type="application/zip",filename="vision-dataset.zip",background=BackgroundTask(path.unlink,missing_ok=True))
    return app

app=create_app()
