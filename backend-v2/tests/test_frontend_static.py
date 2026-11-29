import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tracer_api.frontend_static import mount_frontend


class FrontendStaticTests(unittest.TestCase):
    def test_mount_serves_frontend_and_preserves_api_routes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            dist = Path(tmpdir)
            (dist / "index.html").write_text(
                "<!doctype html><title>TRACER v2</title><div id=\"root\"></div>",
                encoding="utf-8",
            )
            assets = dist / "assets"
            assets.mkdir()
            (assets / "app.js").write_text("console.log('tracer');", encoding="utf-8")

            app = FastAPI()

            @app.get("/api/v2/status")
            def status():
                return {"status": "ok"}

            mounted = mount_frontend(app, dist)
            client = TestClient(app)

            self.assertEqual(mounted, dist.resolve())

            api_response = client.get("/api/v2/status")
            self.assertEqual(api_response.status_code, 200)
            self.assertEqual(api_response.json(), {"status": "ok"})

            root_response = client.get("/")
            self.assertEqual(root_response.status_code, 200)
            self.assertIn("TRACER v2", root_response.text)

            asset_response = client.get("/assets/app.js")
            self.assertEqual(asset_response.status_code, 200)
            self.assertIn("console.log", asset_response.text)

    def test_missing_frontend_directory_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            missing = Path(tmpdir) / "missing"
            with self.assertRaisesRegex(RuntimeError, "does not point to a frontend build"):
                mount_frontend(FastAPI(), missing)

    def test_missing_index_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with self.assertRaisesRegex(RuntimeError, "missing index.html"):
                mount_frontend(FastAPI(), Path(tmpdir))


if __name__ == "__main__":
    unittest.main()
