"""REST API for the React app. Everything except /auth/login needs a JWT (Authorization: Bearer <token>)."""
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel

from app import auth, config
from app.api import service
from app.schemas import ActionRequest

router = APIRouter()
signed_in = [Depends(auth.current_user)]
MAX_UPLOAD_BYTES = 10 * 1024 * 1024


class LoginRequest(BaseModel):
    email: str
    password: str


class RunRequest(BaseModel):
    filename: str  # a file already in data/invoices, e.g. "DF-220.pdf"


@router.post("/auth/login")
def login(req: LoginRequest):
    user = auth.authenticate(req.email, req.password)
    if user is None:
        raise HTTPException(401, "Wrong email or password")
    return {"access_token": auth.create_token(user), "token_type": "bearer", "user": user}


@router.get("/auth/me")
def me(user: dict = Depends(auth.current_user)):
    return user


@router.post("/invoices", dependencies=signed_in)
async def upload_invoice(file: UploadFile = File(...)):
    name = Path(file.filename or "").name  # drops any folder part, so nothing lands outside uploads/
    if not name.lower().endswith(".pdf"):
        raise HTTPException(400, "Only PDF invoices are accepted")
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File is larger than 10 MB")
    if not data.startswith(b"%PDF"):
        raise HTTPException(400, "That file isn't a PDF")
    dest = service.UPLOAD_DIR / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return service.process_file(dest)


@router.post("/invoices/run", dependencies=signed_in)
def run_by_filename(req: RunRequest):
    path = config.INVOICES_DIR / Path(req.filename).name
    if not path.exists():
        raise HTTPException(404, f"{req.filename} not found in data/invoices")
    return service.process_file(path)


@router.post("/invoices/run-all", dependencies=signed_in)
def run_all():
    results = service.process_all()
    return {"processed": len(results), "invoices": service.list_invoices()}


@router.get("/invoices/samples", dependencies=signed_in)
def sample_files():
    return sorted(p.name for p in config.INVOICES_DIR.glob("*.pdf"))


@router.get("/invoices", dependencies=signed_in)
def list_invoices():
    return service.list_invoices()


@router.get("/invoices/{invoice_id}", dependencies=signed_in)
def get_invoice(invoice_id: str):
    d = service.get_detail(invoice_id)
    if d is None:
        raise HTTPException(404, "Invoice not found")
    return d


@router.post("/invoices/{invoice_id}/action")
def act(invoice_id: str, req: ActionRequest, user: dict = Depends(auth.current_user)):
    if req.action in ("approve", "dispute") and user["role"] != "approver":
        raise HTTPException(403, "Only an approver can approve or dispute; a clerk can escalate")
    # who did it comes from the signed token, never from the request body
    d = service.take_action(invoice_id, req.action, req.comment, user["email"])
    if d is None:
        raise HTTPException(404, "Invoice not found")
    return d


@router.post("/invoices/{invoice_id}/full-check", dependencies=signed_in)
def full_check(invoice_id: str):
    d = service.full_check(invoice_id)
    if d is None:
        raise HTTPException(404, "Invoice or its PDF not found")
    return d


@router.get("/stats", dependencies=signed_in)
def stats():
    return service.stats()
