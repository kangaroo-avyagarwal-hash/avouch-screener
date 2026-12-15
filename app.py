import json
import tempfile
from pathlib import Path
import easyocr
from fastapi import FastAPI, File, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from ncaa_screener import (
    NCAAComplianceEngine,
    SAMPLE_CERTIFIED_DB,
    identify_product_from_front_label,
)

app = FastAPI(title="AVOUCH // NCAA Eligibility & Label Telemetry")
BASE_DIR = Path(__file__).resolve().parent

registry_path = BASE_DIR / "certified_registry.json"
if registry_path.exists():
    with open(registry_path, "r", encoding="utf-8") as f:
        REGISTRY_RECORDS = json.load(f)
    CERTIFIED_LOOKUP = {
        f"{item['brand']} {item['product_name']}".lower().strip(): item["cert"]
        for item in REGISTRY_RECORDS
        if item.get("brand") and item.get("product_name")
    }
else:
    REGISTRY_RECORDS = []
    CERTIFIED_LOOKUP = SAMPLE_CERTIFIED_DB

engine = NCAAComplianceEngine(CERTIFIED_LOOKUP)
ocr_reader = easyocr.Reader(["en"], gpu=False)


class ScanRequest(BaseModel):
    brand: str = ""
    product_name: str = ""
    raw_ingredients_text: str


@app.get("/")
def serve_home():
    return FileResponse(BASE_DIR / "static" / "index.html")


@app.post("/api/identify-front")
async def identify_front_label(file: UploadFile = File(...)):
    suffix = Path(file.filename).suffix or ".png"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(await file.read())
        tmp_path = tmp.name
    lines = ocr_reader.readtext(tmp_path, detail=0)
    Path(tmp_path).unlink(missing_ok=True)
    raw_text = " ".join(lines)

    match = identify_product_from_front_label(raw_text, REGISTRY_RECORDS)
    if match:
        return {
            "found": True,
            "brand": match["brand"],
            "product_name": match["product_name"],
            "cert": match["cert"],
            "raw_text": raw_text,
        }
    return {"found": False, "raw_text": raw_text}


@app.post("/api/ocr")
async def ocr_photo(file: UploadFile = File(...)):
    suffix = Path(file.filename).suffix or ".png"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(await file.read())
        tmp_path = tmp.name
    lines = ocr_reader.readtext(tmp_path, detail=0)
    Path(tmp_path).unlink(missing_ok=True)
    return {"text": " | ".join(lines)}


@app.post("/api/screen")
def screen_tub(req: ScanRequest):
    result = engine.evaluate_product(
        brand=req.brand.strip() or "UNLISTED BRAND",
        product_name=req.product_name.strip() or "CUSTOM FORMULA",
        category="Supplement",
        filename_cert="NONE",
        raw_text=req.raw_ingredients_text,
    )
    return {"result": result}


app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")