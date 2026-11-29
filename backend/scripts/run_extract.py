"""Extract every PDF in data/invoices, print JSON, save outputs/extracted.json.
Run from backend/:  python -m scripts.run_extract [--compare]"""
import json
import sys

from app import config
from app.extract.extractor import extract_invoice, regex_extract


def main():
    compare = "--compare" in sys.argv
    pdfs = sorted(config.INVOICES_DIR.glob("*.pdf"))
    out_dir = config.ROOT_DIR / "outputs"
    out_dir.mkdir(exist_ok=True)
    rows, mismatches = [], 0
    for p in pdfs:
        inv, text, method, error = extract_invoice(p)
        row = {"invoice_id": p.stem, "method": method, "error": error, **inv.model_dump()}
        rows.append(row)
        print(json.dumps(row, indent=2, ensure_ascii=False))
        if compare and method == "llm":
            ref = regex_extract(text).model_dump()
            diff = {k: (v, ref[k]) for k, v in inv.model_dump().items()
                    if k not in ("notes", "source_file", "channel") and v != ref[k]}
            if diff:
                mismatches += 1
                print(f"  !! {p.stem}: LLM vs regex differ {diff}")
    (out_dir / "extracted.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n{len(rows)} invoices -> {out_dir / 'extracted.json'}")
    if compare:
        print(f"LLM vs regex mismatches: {mismatches}")


if __name__ == "__main__":
    main()