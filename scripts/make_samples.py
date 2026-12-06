"""Generate fictional Malaysian receipts/invoices for demos and tests.

Writes PNG images (to exercise OCR), text-layer PDFs and one plain-text e-invoice
into data/samples/. All merchants, numbers and people are made up.
Deliberately no receipt is from Johor Bahru, so searching "Johor Bahru"
demonstrates the similar-entity fallback.

Usage: python scripts/make_samples.py
"""

from __future__ import annotations

from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "data" / "samples"

RECEIPTS = [
    dict(file="r01_mutiara_mart.png", merchant="MUTIARA MART SDN BHD", reg="(1234567-K)",
         address=["LOT 12, JALAN TUN RAZAK", "50400 KUALA LUMPUR"], phone="03-2145 6789",
         sst="W10-1808-32000123", doc="INV-2026-00121", date="03/11/2026",
         items=[("WHITE BREAD 400G", 2, 4.20), ("EGGS GRADE A 10S", 1, 6.50),
                ("MALT DRINK 1KG", 1, 24.90)]),
    dict(file="r02_restoran_selera.png", merchant="RESTORAN SELERA KAMPUNG", reg="(SA0123456-A)",
         address=["NO 8, JALAN SS2/24", "47300 PETALING JAYA, SELANGOR"], phone="03-7865 4321",
         sst=None, doc="R-88213", date="05/11/2026",
         items=[("NASI LEMAK AYAM", 2, 9.50), ("TEH TARIK", 2, 2.80), ("ROTI CANAI", 3, 1.60)]),
    dict(file="r03_techwave.png", merchant="TECHWAVE ELECTRONICS SDN BHD", reg="(987654-W)",
         address=["G-15, PLAZA SEKSYEN 7", "40000 SHAH ALAM, SELANGOR"], phone="03-5511 2233",
         sst="B16-1901-22004567", doc="TW/INV/2026/0457", date="07 Nov 2026",
         items=[("USB-C CABLE 1M", 2, 19.90), ("WIRELESS MOUSE", 1, 49.00)]),
    dict(file="r04_farmasi_sihat.png", merchant="FARMASI SIHAT SDN BHD", reg="(555123-D)",
         address=["12 LEBUH CHULIA", "10200 GEORGE TOWN, PENANG"], phone="04-262 7788",
         sst=None, doc="FS-100982", date="09/11/2026",
         items=[("PARACETAMOL 500MG 10S", 2, 3.50), ("VITAMIN C 1000MG", 1, 32.00)]),
    dict(file="r05_kopi_senja.png", merchant="KOPI SENJA TRADING", reg="(PG0765432-T)",
         address=["23 JALAN SULTAN YUSSUF", "30000 IPOH, PERAK"], phone="05-241 9090",
         sst=None, doc="KS-2026-3381", date="10/11/2026",
         items=[("WHITE COFFEE", 2, 4.50), ("KAYA TOAST", 2, 3.80)]),
    dict(file="r06_cahaya_books.png", merchant="CAHAYA BOOKS ENTERPRISE", reg="(MA0098765-H)",
         address=["45 JALAN HANG JEBAT", "75200 MELAKA"], phone="06-282 1144",
         sst=None, doc="CB-77120", date="12/11/2026",
         items=[("EXERCISE BOOK A4", 5, 2.20), ("BALL PEN BLUE", 10, 1.00)]),
    dict(file="r07_borneo_hardware.pdf", merchant="BORNEO HARDWARE SDN BHD", reg="(301245-U)",
         address=["LOT 5, JALAN LINTAS", "88300 KOTA KINABALU, SABAH"], phone="088-234 567",
         sst="S10-1712-31000888", doc="BH-INV-2026-1123", date="14/11/2026",
         bill_to="Nurul Aisyah binti Ahmad",
         items=[("CEMENT 50KG", 10, 22.50), ("PVC PIPE 3M", 4, 15.00)]),
    dict(file="r08_kenyalang_cafe.pdf", merchant="KENYALANG CAFE ENTERPRISE", reg="(KT0451122-P)",
         address=["18 JALAN PADUNGAN", "93100 KUCHING, SARAWAK"], phone="082-412 300",
         sst=None, doc="KC-55019", date="16/11/2026",
         items=[("SARAWAK LAKSA", 2, 12.00), ("KOPI-O PENG", 2, 3.20)]),
    dict(file="r09_seremban_auto.txt", merchant="DESA AUTO PARTS SDN BHD", reg="(712345-M)",
         address=["PT 1234, JALAN RASAH", "70300 SEREMBAN, NEGERI SEMBILAN"], phone="06-761 5566",
         sst="N10-2001-32001111", doc="DAP-E-2026-0088", date="18/11/2026",
         bill_to="Lim Wei Jie",
         items=[("ENGINE OIL 4L", 1, 115.00), ("OIL FILTER", 1, 25.00)]),
]


def receipt_lines(r: dict) -> list[str]:
    width = 40
    rule = "-" * width
    lines = [r["merchant"], r["reg"], *r["address"], f"TEL: {r['phone']}"]
    if r["sst"]:
        lines.append(f"SST ID: {r['sst']}")
    lines += [rule, "TAX INVOICE" if r["sst"] else "RECEIPT",
              f"Invoice No: {r['doc']}", f"Date: {r['date']}  Time: 14:32"]
    if r.get("bill_to"):
        lines.append(f"Bill To: {r['bill_to']}")
    lines += [rule, f"{'ITEM':<24}{'QTY':>5}{'AMOUNT':>11}"]
    subtotal = 0.0
    for name, qty, price in r["items"]:
        amount = qty * price
        subtotal += amount
        lines.append(f"{name:<24}{qty:>5}{amount:>11.2f}")
    lines.append(rule)
    lines.append(f"{'SUBTOTAL':<29}{subtotal:>11.2f}")
    total = subtotal
    if r["sst"]:
        tax = round(subtotal * 0.06, 2)
        total += tax
        lines.append(f"{'SST 6%':<29}{tax:>11.2f}")
    cash = float(int(total // 10 + 1) * 10)
    lines += [f"{'TOTAL':<26}{'RM ' + format(total, '.2f'):>14}",
              f"{'CASH':<29}{cash:>11.2f}",
              f"{'CHANGE':<29}{cash - total:>11.2f}",
              rule, "THANK YOU, PLEASE COME AGAIN"]
    return lines


def write_png(path: Path, lines: list[str]) -> None:
    from PIL import Image, ImageDraw, ImageFont

    # Courier New, as in the PDFs. Not Consolas: its zero has a dot inside, which
    # Tesseract reads as "@" ("50400" -> "5040@"), losing phone and registration numbers.
    try:
        font = ImageFont.truetype("cour.ttf", 22)
    except OSError:
        font = ImageFont.load_default()
    line_h, margin = 32, 30
    width = max(font.getlength(line) for line in lines)
    img = Image.new("RGB", (round(width) + 2 * margin, len(lines) * line_h + 2 * margin), "white")
    draw = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        draw.text((margin, margin + i * line_h), line, fill="black", font=font)
    img.save(path)


def write_pdf(path: Path, lines: list[str]) -> None:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=320, height=40 + 13 * len(lines))
    page.insert_text((20, 30), "\n".join(lines), fontname="cour", fontsize=9)
    doc.save(path)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for r in RECEIPTS:
        path, lines = OUT / r["file"], receipt_lines(r)
        if path.suffix == ".png":
            write_png(path, lines)
        elif path.suffix == ".pdf":
            write_pdf(path, lines)
        else:
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("wrote", path.relative_to(OUT.parent.parent))


if __name__ == "__main__":
    main()
