"""Integration tests with real local images and an isolated dataset adapter."""
import io
import tempfile
import time
import unittest
import zipfile
import csv
from pathlib import Path
from PIL import Image
from fastapi.testclient import TestClient
from vdb.api import create_app

def photo(index=0):
    buffer=io.BytesIO()
    Image.new("RGB",(300,400),((index*31)%255,100,150)).save(buffer,"PNG")
    return buffer.getvalue()

class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        def provider(config,job_id):
            for i in range(config["max_samples"]):
                file=self.root/f"sample_{i}.png"
                file.write_bytes(photo(i+5))
                yield file,{"source":"open-images-v7","source_id":str(i),"source_split":config["split"],"labels":["Test object"],"license":"CC BY 2.0","author":"Test author","source_uri":"https://example.test/photo"},""
        self.client=TestClient(create_app(self.root/"workspace",provider))
        self.client.__enter__()
        self.pid=self.client.post("/api/projects",json={"name":"Test dataset"}).json()["id"]

    def tearDown(self):
        self.client.__exit__(None,None,None)
        self.temp.cleanup()

    def upload(self,index):
        return self.client.post(f"/api/projects/{self.pid}/upload",params={"filename":f"photo_{index}.png"},content=photo(index))

    def test_import_review_split_export(self):
        ids=[]
        for i in range(3):
            r=self.upload(i)
            self.assertEqual(r.status_code,201)
            ids.append(r.json()["image"]["id"])
        self.assertTrue(self.upload(0).json()["duplicate"])
        self.assertEqual(self.client.get(f"/api/projects/{self.pid}/images").json()["total"],3)
        self.assertEqual(self.client.get(f"/api/images/{ids[0]}/preview").headers["content-type"],"image/jpeg")
        self.assertEqual(self.client.patch(f"/api/images/{ids[0]}",json={"rights_verified":True}).status_code,400)
        for id in ids[:2]:
            r=self.client.patch(f"/api/images/{id}",json={"status":"accepted","caption":"A test object","category":"objects","license":"CC0","source_uri":"local:test","rights_evidence":"Owned test image","rights_verified":True})
            self.assertEqual(r.status_code,200)
        self.client.patch(f"/api/images/{ids[2]}",json={"status":"rejected"})
        self.assertEqual(self.client.get(f"/api/projects/{self.pid}/export").status_code,200)
        self.assertEqual(self.client.post(f"/api/projects/{self.pid}/splits",json={"train":1,"validation":0,"test":0}).status_code,400)
        self.assertEqual(self.client.post(f"/api/projects/{self.pid}/splits",json={"train":1,"validation":1,"test":0,"seed":42}).status_code,200)
        export=self.client.get(f"/api/projects/{self.pid}/export")
        self.assertEqual(export.status_code,200)
        with zipfile.ZipFile(io.BytesIO(export.content)) as archive:
            rows=list(csv.DictReader(io.StringIO(archive.read("manifest.csv").decode())))
            self.assertEqual(len(rows),2)
            self.assertEqual({r["split"] for r in rows},{"train","validation"})
            self.assertTrue(all(r["filename"] in archive.namelist() for r in rows))
            self.assertNotIn(ids[2],archive.read("manifest.csv").decode())
        changed=self.client.patch(f"/api/images/{ids[0]}",json={"license":"new license"}).json()
        self.assertFalse(changed["rights_verified"])

    def test_export_requires_only_one_accepted_image(self):
        accepted = self.upload(0).json()["image"]["id"]
        pending = self.upload(1).json()["image"]["id"]
        rejected = self.upload(2).json()["image"]["id"]
        self.client.patch(f"/api/images/{rejected}",json={"status":"rejected"})
        url = f"/api/projects/{self.pid}/export"
        self.assertEqual(self.client.get(url).status_code,400)
        self.assertEqual(self.client.patch(f"/api/images/{accepted}",json={"status":"accepted"}).status_code,200)
        export = self.client.get(url)
        self.assertEqual(export.status_code,200)
        with zipfile.ZipFile(io.BytesIO(export.content)) as archive:
            rows = list(csv.DictReader(io.StringIO(archive.read("manifest.csv").decode())))
            self.assertEqual(len(rows),1)
            row = rows[0]
            self.assertEqual(row["id"],accepted)
            self.assertEqual(row["split"],"")
            self.assertEqual(row["license"],"")
            self.assertEqual(row["rights_verified"],"False")
            self.assertTrue(row["filename"].startswith("images/unassigned/"))
            self.assertEqual(archive.read(row["filename"]),photo(0))
            self.assertNotIn(pending,archive.read("metadata.jsonl").decode())
            self.assertNotIn(rejected,archive.read("metadata.jsonl").decode())
        self.assertEqual(self.client.get(f"/api/projects/{self.pid}/images").json()["total"],3)

    def test_background_adapter_and_source_metadata(self):
        r=self.client.post(f"/api/projects/{self.pid}/imports",json={"max_samples":3,"classes":["Cat"]})
        self.assertEqual(r.status_code,202)
        for _ in range(100):
            job=self.client.get(f"/api/projects/{self.pid}/jobs").json()[0]
            if job["status"] in ("completed","failed"): break
            time.sleep(.02)
        self.assertEqual(job["status"],"completed",job["message"])
        self.assertEqual(job["imported"],3)
        images=self.client.get(f"/api/projects/{self.pid}/images").json()["items"]
        self.assertEqual(images[0]["source"],"open-images-v7")
        self.assertEqual(images[0]["labels"],["Test object"])
        self.assertFalse(images[0]["rights_verified"])

    def test_boundary_validation(self):
        self.assertEqual(self.client.get("/api/projects",headers={"Origin":"https://untrusted.test"}).status_code,403)
        self.assertEqual(self.client.post(f"/api/projects/{self.pid}/upload?filename=bad.jpg",content=b"not an image").status_code,400)
        self.assertEqual(self.client.post(f"/api/projects/{self.pid}/imports",json={"max_samples":501}).status_code,422)

if __name__=="__main__":
    unittest.main()
